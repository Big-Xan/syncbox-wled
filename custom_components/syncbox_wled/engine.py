"""Runtime: listen for sync-box broadcasts, smooth, and stream to WLED over DDP."""
from __future__ import annotations

import asyncio
import logging
import socket
import struct
import time
from collections.abc import Callable

from .const import DDP_PORT, DEFAULT_BRIGHTNESS, DEFAULT_SMOOTHING, DEFAULT_SNAP, FPS, IDLE_TIMEOUT, STATUS_INTERVAL
from .layout import LoopLayout, Mapper
from .protocol import PORT, RGB, Frame, average, decode

_LOGGER = logging.getLogger(__name__)


class _Listener(asyncio.DatagramProtocol):
    def __init__(self, on_frame: Callable[[Frame], None]) -> None:
        self._on_frame = on_frame

    def datagram_received(self, data: bytes, addr) -> None:  # noqa: ANN001
        frame = decode(data)
        if frame:
            self._on_frame(frame)


class SyncEngine:
    """One engine per config entry (one WLED target)."""

    def __init__(self, host: str, led_count: int, layout: LoopLayout, on_status: Callable[[], None]) -> None:
        self.host = host
        self.mapper = Mapper(layout, led_count)
        self._on_status = on_status
        # user settings (restored by the entities)
        self.enabled = True
        self.brightness = DEFAULT_BRIGHTNESS
        self.smoothing = DEFAULT_SMOOTHING
        self.snap = DEFAULT_SNAP
        self.hue = None  # optional HueOutput
        self.hue_enabled = True
        # live state
        self.frame: Frame | None = None
        self.last_rx = 0.0
        self.rate = 0.0
        self._rx_count = 0
        self._cur: list[list[float]] | None = None
        self._rx_transport: asyncio.DatagramTransport | None = None
        self._tx: socket.socket | None = None
        self._task: asyncio.Task | None = None
        self._seq = 0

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
        self._tx = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        self._tx.setblocking(False)
        self._task = loop.create_task(self._run(), name=f"syncbox_wled {self.host}")

    async def stop(self) -> None:
        if self.hue is not None:
            await self.hue.stop()
        if self._task:
            self._task.cancel()
            try:
                await self._task
            except asyncio.CancelledError:
                pass
        if self._rx_transport:
            self._rx_transport.close()
        if self._tx:
            self._tx.close()

    def _got_frame(self, frame: Frame) -> None:
        self.frame = frame
        self.last_rx = time.monotonic()
        self._rx_count += 1

    def _send(self, data: bytes) -> None:
        self._seq = self._seq % 15 + 1
        hdr = struct.pack(">BBBBIH", 0x41, self._seq, 0x01, 0x01, 0, len(data))
        try:
            self._tx.sendto(hdr + data, (self.host, DDP_PORT))  # type: ignore[union-attr]
        except OSError as err:  # WLED offline, network hiccup
            _LOGGER.debug("DDP send to %s failed: %s", self.host, err)

    def _step(self) -> bytes | None:
        f = self.frame
        if not (f and self.streaming):
            return None
        if self._cur is None or len(self._cur) != len(f.zones):
            self._cur = [list(map(float, z)) for z in f.zones]
        s = self.smoothing
        for c, t in zip(self._cur, f.zones):
            delta = max(abs(t[j] - c[j]) for j in range(3))
            a = s + (1 - s) * min(1.0, delta / max(1.0, self.snap))  # big jumps snap through
            for j in range(3):
                c[j] += (t[j] - c[j]) * a
        if not self.enabled:
            return None
        return self.mapper.render(self._cur, f.cols, f.rows, self.brightness / 100.0)

    async def _run(self) -> None:
        period = 1.0 / FPS
        next_status = time.monotonic() + STATUS_INTERVAL
        while True:
            start = time.monotonic()
            data = self._step()
            if data:
                self._send(data)
            if self.hue is not None:
                f = self.frame
                live = bool(self.hue_enabled and f and self.streaming and self._cur)
                self.hue.update(self._cur, f.cols if f else 0, f.rows if f else 0, self.brightness / 100.0, live)
            if start >= next_status:
                self.rate = self._rx_count / STATUS_INTERVAL
                self._rx_count = 0
                next_status = start + STATUS_INTERVAL
                self._on_status()
            await asyncio.sleep(max(0.0, period - (time.monotonic() - start)))
