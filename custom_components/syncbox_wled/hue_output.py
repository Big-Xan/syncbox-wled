"""Hue Entertainment output: stream screen colours to a Hue entertainment area."""
from __future__ import annotations

import asyncio
import logging
import time

import aiohttp

from .hue_stream import HueStream, HueStreamError
from .outputs import OutputBase
from .protocol import RGB
from .regions import average, region_cells
from .roommap import sample

_LOGGER = logging.getLogger(__name__)

HUE_FPS = 25
STOP_AFTER = 5.0  # s without screen data before releasing the lamps


def channel_zone(x: float, z: float, cols: int, rows: int) -> tuple[int, int]:
    """Map a Hue channel position (x: -1 left .. 1 right, z: -1 floor .. 1 ceiling) to a screen cell."""
    col = round((max(-1.0, min(1.0, x)) + 1) / 2 * (cols - 1))
    row = round((1 - (max(-1.0, min(1.0, z)) + 1) / 2) * (rows - 1))
    return row, col


class HueOutput(OutputBase):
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
        self.channel_info: list[dict] = []  # for the room card: id, name, Hue position
        self._pending: asyncio.Task | None = None  # connecting to the bridge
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

    async def _start(self) -> None:
        try:
            info = await self._api("GET")
            cfg = info["data"][0]
            self._channels = {c["channel_id"]: (c["position"]["x"], c["position"]["z"]) for c in cfg["channels"]}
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

    async def stop(self) -> None:
        if self._pending:  # otherwise the stream would open after this and stay open
            await asyncio.wait({self._pending})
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
            asyncio.get_running_loop().create_task(self.stop())
            return
        if not streaming:
            return
        if not self._stream:
            if not self._pending and now >= self._retry_after:
                self._pending = asyncio.get_running_loop().create_task(self._start())
            return
        if now - self._last_send < 1 / HUE_FPS:
            return
        self._last_send = now
        frame: dict[int, RGB] = {}
        for ch, (x, z) in self._channels.items():
            if self.room and ch in self.room:
                v = sample(zones, cols, rows, *self.room[ch])
            elif ch in self.overrides:
                v = average(zones, region_cells(self.overrides[ch], cols, rows))
            else:
                r, c = channel_zone(x, z, cols, rows)
                v = zones[r * cols + c]
            frame[ch] = tuple(min(255, int(v[i] * brightness)) for i in range(3))  # type: ignore[assignment]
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
                        names[svc["rid"]] = dev["metadata"]["name"]
            self.channel_info = [{
                "channel": c["channel_id"],
                "name": ", ".join(names.get(m["service"]["rid"], "?") for m in c.get("members", [])) or f"Channel {c['channel_id']}",
                "position": c["position"],
            } for c in cfg["channels"]]
        except (aiohttp.ClientError, asyncio.TimeoutError, KeyError, IndexError) as err:
            _LOGGER.debug("Hue channel lookup failed: %s", err)
        return self.channel_info
