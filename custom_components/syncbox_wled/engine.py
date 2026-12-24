"""Runtime: listen for sync-box broadcasts, smooth, and stream to WLED over DDP."""
from __future__ import annotations

import asyncio
import colorsys
import logging
import socket
import time
from collections.abc import Callable

from .const import DEFAULT_BRIGHTNESS, DEFAULT_SMOOTHING, DEFAULT_SNAP, FPS, IDLE_TIMEOUT, STATUS_INTERVAL
from .protocol import PORT, RGB, Frame, average, decode
from .sources import SourceFilter

# Match testPattern(6, 4) in the card without inventing a received frame.
_RAINBOW = tuple(
    tuple(c * 255 for c in colorsys.hls_to_rgb(((345 + 53 * col + 4 * row) % 360) / 360, .72 - row * .125, .82))
    for row in range(4) for col in range(6)
)

_LOGGER = logging.getLogger(__name__)


class _Listener(asyncio.DatagramProtocol):
    def __init__(self, on_frame: Callable[[Frame, str], None]) -> None:
        self._on_frame = on_frame

    def datagram_received(self, data: bytes, addr) -> None:  # noqa: ANN001
        frame = decode(data)
        if frame:
            self._on_frame(frame, addr[0])


class BoxReceiver:
    """One UDP binding per HA instance. Each engine filters by sender."""

    def __init__(self) -> None:
        self.engines: set[SyncEngine] = set()
        self.transport = None
        self.lock = asyncio.Lock()

    async def attach(self, engine: SyncEngine) -> None:
        async with self.lock:
            if not self.engines:
                await self._open()
            self.engines.add(engine)
            engine.attached = time.monotonic()

    async def _open(self) -> None:
        loop = asyncio.get_running_loop()
        sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        sock.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        if hasattr(socket, "SO_REUSEPORT"):
            sock.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEPORT, 1)
        sock.setsockopt(socket.SOL_SOCKET, socket.SO_BROADCAST, 1)
        try:
            sock.bind(("", PORT))
            self.transport, _ = await loop.create_datagram_endpoint(lambda: _Listener(self.dispatch), sock=sock)
        except BaseException:
            sock.close()
            raise

    def dispatch(self, frame: Frame, ip: str) -> None:
        for engine in self.engines:
            engine._got_frame(frame, ip)

    def check(self, engine: SyncEngine, now: float) -> tuple[set[str], bool]:
        """Addresses a silent box may have moved to, and whether it is silent at all."""
        silent = engine.sources.silent(now, engine.attached)
        return (engine.sources.newcomers(now) - {e.sources.current for e in self.engines} if silent else set()), silent

    def detach(self, engine: SyncEngine) -> None:
        self.engines.discard(engine)
        if not self.engines and self.transport:
            self.transport.close()
            self.transport = None


class SyncEngine:
    """One engine per sync box: receives, smooths, and feeds every output."""

    def __init__(self, on_status: Callable[[], None], box_ip: str | None = None,
                 receiver: BoxReceiver | None = None) -> None:
        self._on_status = on_status
        self.sources = SourceFilter(box_ip)
        self._warned: set[str] = set()
        self.attached = 0.0
        self.on_sources: Callable[[set[str], bool], None] | None = None  # set for a box with a fixed address
        self.suggested: set[str] = set()  # new addresses the user is being asked about
        self.revision = self.live_revision = ""  # stored versions of the presets and of the live room
        self.outputs: list = []  # OutputBase instances, one per sub-entry
        self.room: dict | None = None  # placements from the room card
        # user settings (restored by the entities)
        self.enabled = True
        self.brightness = DEFAULT_BRIGHTNESS
        self.smoothing = DEFAULT_SMOOTHING
        self.snap = DEFAULT_SNAP
        # live state
        self.frame: Frame | None = None
        self.last_rx = 0.0
        self.rate = 0.0
        self._rx_count = 0
        self._cur: list[list[float]] | None = None
        self.receiver = receiver or BoxReceiver()
        self.presets: dict[str, dict[str, int]] = {}
        self.area: str | None = None
        self.layout_names = []
        self.trial = None
        self.misplaced = False  # placing the stored room failed; the next read tries again
        self.balance = 1.0
        self.tv_reference = None
        self.tv_flags = {"start_with_tv": False, "stop_with_tv": False, "follow_brightness": False}
        self._changing = False
        self._area_lock = asyncio.Lock()
        self._task: asyncio.Task | None = None

    def output(self, subentry_id: str):  # noqa: ANN201
        return next((o for o in self.outputs if o.subentry_id == subentry_id), None)

    @property
    def zones(self) -> list[list[float]] | None:
        """Smoothed zone colours (what the outputs are showing)."""
        return self._cur

    @property
    def streaming(self) -> bool:
        return self.frame is not None and time.monotonic() - self.last_rx < IDLE_TIMEOUT

    def side_colour(self, side: str) -> RGB | None:
        f = self.frame
        if not f or not self.streaming:
            return None
        if side == "left":
            return average(f.column(0))
        if side == "right":
            return average(f.column(f.cols - 1))
        return average(f.zones)

    async def start(self) -> None:
        await self.receiver.attach(self)
        loop = asyncio.get_running_loop()
        self._task = loop.create_task(self._run(), name="syncbox_wled engine")

    async def stop(self) -> None:
        if self.trial:
            self.trial["timer"].cancel()
            self.trial = None
        if self._task:
            self._task.cancel()
            try:
                await self._task
            except asyncio.CancelledError:
                pass
        for o in self.outputs:
            try:
                await o.stop()
                o.close()
            except Exception:  # noqa: BLE001 - never block unload
                _LOGGER.exception("stopping output %s", o.title)
        self.receiver.detach(self)

    def level(self, sid: str) -> int:
        if sid in self.presets:
            return 100 if sid == self.area else 0
        base = self.presets.get(self.area, {}).get(sid, 100)
        if self.room and self.room.get("area_ref", self.area) == self.area:
            return self.room.get("levels", {}).get(sid, base)
        return base

    async def select_area(self, sid: str) -> None:
        async with self._area_lock:
            if sid == self.area:
                return
            self._changing = True
            try:
                for output in self.outputs:
                    key = output.subentry_id
                    if key == self.area or (self.level(key) and not self.presets[sid].get(key, 100)):
                        try:
                            await output.stop()
                        except Exception:  # noqa: BLE001 - one output must not leave the switch half done
                            _LOGGER.exception("Could not stop %s", output.title)
                self.area = sid
            finally:
                self._changing = False
            self._on_status()

    def _got_frame(self, frame: Frame, ip: str) -> None:
        now = time.monotonic()
        if not self.sources.accept(ip, now):
            if self.sources.box_ip is None and ip not in self._warned and len(self._warned) < 16:
                self._warned.add(ip)
                _LOGGER.warning("Another sync box is broadcasting from %s; following %s and ignoring it. "
                                "Set the box IP in this integration's options to choose which one to use",
                                ip, self.sources.current)
            return
        self.frame = frame
        self.last_rx = now
        self._rx_count += 1

    def _smooth(self) -> bool:
        f = self.frame
        if not (f and self.streaming):
            return False
        if self._cur is None or len(self._cur) != len(f.zones):
            self._cur = [list(map(float, z)) for z in f.zones]
        s = self.smoothing
        for c, t in zip(self._cur, f.zones):
            delta = max(abs(t[j] - c[j]) for j in range(3))
            a = s + (1 - s) * min(1.0, delta / max(1.0, self.snap))  # big jumps snap through
            for j in range(3):
                c[j] += (t[j] - c[j]) * a
        return True

    def _sending(self, picture: bool) -> bool:
        """Whether colours go out at all, given that there is a picture or not."""
        if not self.trial:
            return picture and self.enabled
        mode = self.trial["mode"]
        return ((mode == "rainbow" or picture and (self.enabled or mode == "temporary_live"))
                and time.monotonic() < self.trial["until"])

    def feeds(self, output, picture: bool) -> bool:  # noqa: ANN001
        """Whether this output gets those colours."""
        return bool(self._sending(picture) and output.enabled and not output.idle and self.level(output.subentry_id)
                    and not self._changing)

    def _tick(self) -> None:
        have = self._smooth()
        f = self.frame
        cols, rows = (f.cols, f.rows) if f else (0, 0)
        zones = self._cur
        if self.trial and self.trial["mode"] == "rainbow":
            zones, cols, rows = _RAINBOW, 6, 4
        for o in self.outputs:
            level = self.level(o.subentry_id)
            live = o.live = self.feeds(o, have)
            try:
                o.update(zones, cols, rows, self.balance * self.brightness / 100.0 * o.brightness / 100.0 * level / 100, live)
            except Exception:  # noqa: BLE001 - one bad output must not stop the others
                _LOGGER.exception("output %s failed", o.title)

    async def _run(self) -> None:
        period = 1.0 / FPS
        next_status = time.monotonic() + STATUS_INTERVAL
        while True:
            start = time.monotonic()
            self._tick()
            if start >= next_status:
                self.rate = self._rx_count / STATUS_INTERVAL
                self._rx_count = 0
                self.sources.update_rates(STATUS_INTERVAL)
                next_status = start + STATUS_INTERVAL
                self._on_status()
                if self.on_sources:
                    self.on_sources(*self.receiver.check(self, start))
            await asyncio.sleep(max(0.0, period - (time.monotonic() - start)))
