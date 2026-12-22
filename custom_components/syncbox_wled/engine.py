"""Runtime: listen for sync-box broadcasts, smooth, and stream to WLED over DDP."""
from __future__ import annotations

import asyncio
import logging
import socket
import time
from collections.abc import Callable

from .const import DEFAULT_BRIGHTNESS, DEFAULT_SMOOTHING, DEFAULT_SNAP, FPS, IDLE_TIMEOUT, STATUS_INTERVAL
from .protocol import PORT, RGB, Frame, average, decode
from .sources import SourceFilter

_LOGGER = logging.getLogger(__name__)


class _Listener(asyncio.DatagramProtocol):
    def __init__(self, on_frame: Callable[[Frame, str], None]) -> None:
        self._on_frame = on_frame

    def datagram_received(self, data: bytes, addr) -> None:  # noqa: ANN001
        frame = decode(data)
        if frame:
            self._on_frame(frame, addr[0])


class SyncEngine:
    """One engine per sync box: receives, smooths, and feeds every output."""

    def __init__(self, on_status: Callable[[], None], box_ip: str | None = None) -> None:
        self._on_status = on_status
        self.sources = SourceFilter(box_ip)
        self._warned: set[str] = set()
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
        self._rx_transport: asyncio.DatagramTransport | None = None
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
        loop = asyncio.get_running_loop()
        sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        sock.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        if hasattr(socket, "SO_REUSEPORT"):
            sock.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEPORT, 1)
        sock.setsockopt(socket.SOL_SOCKET, socket.SO_BROADCAST, 1)
        sock.bind(("", PORT))
        self._rx_transport, _ = await loop.create_datagram_endpoint(lambda: _Listener(self._got_frame), sock=sock)
        self._task = loop.create_task(self._run(), name="syncbox_wled engine")

    async def stop(self) -> None:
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
        if self._rx_transport:
            self._rx_transport.close()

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

    def _tick(self) -> None:
        have = self._smooth()
        f = self.frame
        cols, rows = (f.cols, f.rows) if f else (0, 0)
        for o in self.outputs:
            live = bool(have and self.enabled and o.enabled and not o.idle)
            try:
                o.update(self._cur, cols, rows, self.brightness / 100.0 * o.brightness / 100.0, live)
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
            await asyncio.sleep(max(0.0, period - (time.monotonic() - start)))
