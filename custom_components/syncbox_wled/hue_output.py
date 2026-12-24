"""Hue Entertainment output: stream screen colours to a Hue entertainment area."""
from __future__ import annotations

import asyncio
import logging
import time

import aiohttp

from .hue_stream import HueStream, HueStreamError
from .outputs import HIGHLIGHT, OutputBase
from .protocol import RGB
from .regions import average, region_cells
from .roommap import sample_source

_LOGGER = logging.getLogger(__name__)

HUE_FPS = 25
STOP_AFTER = 5.0  # s without screen data before releasing the lamps


def channel_zone(x: float, z: float, cols: int, rows: int) -> tuple[int, int]:
    """Map a Hue channel position (x: -1 left .. 1 right, z: -1 floor .. 1 ceiling) to a screen cell."""
    col = round((max(-1.0, min(1.0, x)) + 1) / 2 * (cols - 1))
    row = round((1 - (max(-1.0, min(1.0, z)) + 1) / 2) * (rows - 1))
    return row, col


def strip_groups(channels: list[dict]) -> dict[str, list[int]]:
    """Only group separately addressable segments of one entertainment service."""
    services = {}
    for channel in channels:
        members = channel.get("members", [])
        if len(members) != 1 or not isinstance(members[0].get("index"), int):
            continue
        member = members[0]
        channel_id = channel["channel_id"] if "channel_id" in channel else channel["channel"]
        services.setdefault(member["service"]["rid"], []).append((member["index"], channel_id))
    return {rid: [ch for _, ch in sorted(items)] for rid, items in services.items()
            if len(items) > 1 and sorted(i for i, _ in items) == list(range(len(items)))}


def member_key(channel):
    return "|".join(sorted(f"{m['service']['rid']}:{m.get('index', 0)}" for m in channel.get("members", [])))


class HueOutput(OutputBase):
    flashes_alone = True

    def __init__(self, subentry_id: str, title: str, session: aiohttp.ClientSession, host: str, app_key: str,
                 client_key: str, config_id: str, overrides: dict[int, str] | None = None) -> None:
        super().__init__(subentry_id, title)
        self.overrides = overrides or {}  # channel id -> region spec, instead of the Hue position
        self._session = session
        self.host = host
        self._app_key = app_key
        self._client_key = client_key
        self.config_id = config_id
        self._stream: HueStream | None = None
        self._channels: dict[int, tuple[float, float]] = {}  # id -> (x, z)
        self.strips = {}
        self._live_strips = {}
        self.positions = {}
        self._refresh_task = None
        self._refresh_after = 0.0
        self.expected_strips = {}
        self.gains = {}
        self.expected = {}
        self.members = {}
        self.identify_channels = set()
        self._devices: dict[str, str] = {}  # entertainment service -> its device
        self.channel_info: list[dict] = []  # for the room card: id, name, Hue position
        self._pending: asyncio.Task | None = None
        self._lock = asyncio.Lock()  # one request at a time decides what the area does
        self._last_send = 0.0
        self._last_data = 0.0
        self._retry_after = 0.0
        self.active = False
        self.error: str | None = None

    async def _api(self, method: str, body: dict | None = None) -> dict:
        url = f"https://{self.host}/clip/v2/resource/entertainment_configuration/{self.config_id}"
        async with self._session.request(method, url, json=body, ssl=False,
                                         headers={"hue-application-key": self._app_key},
                                         timeout=aiohttp.ClientTimeout(total=5)) as r:
            return await r.json(content_type=None)

    def _set_channels(self, channels):
        positions = {c["channel_id"]: c["position"] for c in channels}
        members = {c["channel_id"]: member_key(c) for c in channels}
        mapped = {ch: (p["x"], p["z"]) for ch,p in positions.items()}
        self._live_strips = strip_groups(channels)
        self.members, self.positions, self._channels = members, positions, mapped
        self._refresh_after = time.monotonic() + 30

    async def flash(self, channels: set[int] | None = None) -> None:
        """Let the bridge blink the lamps. Starting a stream for this would turn the rest of the area black.

        The bridge blinks whole lamps, so a gradient strip can't show a single segment this way.
        """
        wanted = set(channels or ())  # identify_channels may belong to the next tap by the time the bridge answers
        async with self._lock:
            if self._closed:
                return
            await self._halt()
            info = self.channel_info or await self.fetch_channels()
            services = {m["service"]["rid"] for c in info if c["channel"] in wanted for m in c["members"]}
            devices = {self._devices[rid] for rid in services if rid in self._devices}
            if not devices:
                raise HueStreamError("lamp not found")
            for device in devices:
                async with self._session.put(f"https://{self.host}/clip/v2/resource/device/{device}", ssl=False,
                                             json={"identify": {"action": "identify"}},
                                             headers={"hue-application-key": self._app_key},
                                             timeout=aiohttp.ClientTimeout(total=5)) as r:
                    r.raise_for_status()

    async def _refresh_positions(self):
        """Read positions without starting or interrupting an entertainment stream."""
        try:
            cfg = (await self._api("GET"))["data"][0]
            if self.active:
                self._set_channels(cfg["channels"])
        except (aiohttp.ClientError, asyncio.TimeoutError, KeyError, IndexError, ValueError, TypeError) as err:
            _LOGGER.debug("Keeping last Hue positions after refresh failed: %s", err)

    async def _start(self) -> None:
        async with self._lock:
            await self._connect()

    async def _connect(self) -> None:
        try:
            info = await self._api("GET")
            cfg = info["data"][0]
            self._set_channels(cfg["channels"])
            await self._api("PUT", {"action": "start"})
            stream = HueStream(self.host, self._app_key, self._client_key, self.config_id)
            await asyncio.get_running_loop().run_in_executor(None, stream.connect)
            stream.sock.setblocking(False)  # type: ignore[union-attr]
            self._stream = stream
            self.active, self.error = True, None
            _LOGGER.info("Hue entertainment streaming started on %s", self.host)
        except (HueStreamError, OSError, aiohttp.ClientError, KeyError, IndexError, asyncio.TimeoutError) as err:
            self.error = str(err) or type(err).__name__
            self._retry_after = time.monotonic() + 15
            _LOGGER.warning("Hue entertainment start failed: %s", self.error)
        finally:
            self._pending = None

    async def _release(self) -> None:
        if self._pending:
            await self._pending
        async with self._lock:
            await self._halt()

    async def _halt(self) -> None:
        if self._refresh_task:
            self._refresh_task.cancel()
            await asyncio.gather(self._refresh_task, return_exceptions=True)
            self._refresh_task = None
        if self._stream:
            self._stream.close()
            self._stream = None
        if self.active:
            self.active = False
            try:
                await self._api("PUT", {"action": "stop"})
            except (aiohttp.ClientError, asyncio.TimeoutError):
                pass

    def update(self, zones, cols: int, rows: int, brightness: float, streaming: bool) -> None:  # noqa: ANN001
        """Called every engine tick from the event loop."""
        now = time.monotonic()
        if streaming:
            self._last_data = now
        elif self.active and now - self._last_data > STOP_AFTER:
            if not self._lock.locked():
                asyncio.get_running_loop().create_task(self._release())
            return
        if not streaming:
            return
        if not self._stream:
            if not self._pending and not self._lock.locked() and now >= self._retry_after:
                self._pending = asyncio.get_running_loop().create_task(self._start())
            return
        if self.active and now >= self._refresh_after and (not self._refresh_task or self._refresh_task.done()):
            self._refresh_after = now + 30
            self._refresh_task = asyncio.create_task(self._refresh_positions())
        if now - self._last_send < 1 / HUE_FPS:
            return
        self._last_send = now
        frame: dict[int, RGB] = {}
        for ch, (x, z) in self._channels.items():
            matched = not self.expected.get(ch) or self.expected[ch] == self.members.get(ch)
            if expected := self.expected_strips.get(ch):
                matched = self._live_strips.get(expected[0]) == expected[1]
            strip = self.strips.get(ch) if matched else None
            if strip and self._live_strips.get(strip[0]) == strip[1]:
                v = sample_source(zones, cols, rows, strip[2])
            elif matched and self.room and ch in self.room:
                v = sample_source(zones, cols, rows, self.room[ch])
            elif ch in self.overrides:
                v = average(zones, region_cells(self.overrides[ch], cols, rows))
            else:
                r, c = channel_zone(x, z, cols, rows)
                v = zones[r * cols + c]
            gain = self.gains.get(ch, 100) / 100 if matched else 1
            if ch in self.identify_channels and (pulse := self.pulse(now)):
                v, gain = tuple(c*pulse for c in HIGHLIGHT), 1  # a muted lamp can be found too
            frame[ch] = tuple(min(255, int(v[i] * brightness * gain)) for i in range(3))  # type: ignore[assignment]
        try:
            self._stream.send(frame)
        except OSError as err:
            self.error = str(err)
            self._stream.close()
            self._stream = None
            self._retry_after = now + 5

    async def fetch_channels(self) -> list[dict]:
        """Channels with lamp names and Hue positions (-1..1), for placing them in the room."""
        try:
            cfg = (await self._api("GET"))["data"][0]
            names: dict[str, str] = {}
            hdr = {"hue-application-key": self._app_key}
            async with self._session.get(f"https://{self.host}/clip/v2/resource/device", ssl=False, headers=hdr,
                                         timeout=aiohttp.ClientTimeout(total=5)) as r:
                devices = (await r.json(content_type=None))["data"]
            for dev in devices:
                for svc in dev.get("services", []):
                    if svc["rtype"] == "entertainment":
                        self._devices[svc["rid"]] = dev["id"]
                        names[svc["rid"]] = dev["metadata"]["name"]
            self.channel_info = [{
                "channel": c["channel_id"], "members": c.get("members", []),
                "name": ", ".join(names.get(m["service"]["rid"], "?") for m in c.get("members", [])) or f"Channel {c['channel_id']}",
                "position": c["position"],
            } for c in cfg["channels"]]
        except (aiohttp.ClientError, asyncio.TimeoutError, KeyError, IndexError) as err:
            _LOGGER.debug("Hue channel lookup failed: %s", err)
        return self.channel_info
