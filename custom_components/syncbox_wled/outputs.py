"""Outputs: where the smoothed screen colours go.

Every output implements ``update(zones, cols, rows, brightness, live)`` (called
every engine tick, ~40 Hz, from the event loop) and ``async stop()``.
``brightness`` is 0..1 and already combines the global and per-output sliders.
"""
from __future__ import annotations

import asyncio
import logging
import socket
import struct
import time

from homeassistant.core import HomeAssistant

from .const import DDP_PORT, FPS
from .regions import average, region_cells
from .roommap import sample_source

_LOGGER = logging.getLogger(__name__)

RELEASE_AFTER = 5.0  # s without screen data before plain lights are restored
IDENTIFY_FOR = 0.85  # s
SERVICE_WAIT = 5.0   # s to wait for a light that doesn't answer
SETTLE = 2.0         # s in which a light may still report the colour it had before it was put back
HIGHLIGHT = (255, 235, 186)


class OutputBase:
    def __init__(self, subentry_id: str, title: str) -> None:
        self.subentry_id = subentry_id
        self.title = title
        self.enabled = True
        self.brightness = 100.0  # per-output %, restored by its number entity
        self.room = None  # placement from the room card; overrides the configured mapping when set
        self.idle = False  # True when a room layout exists but this output isn't placed in it

    live = False  # the engine is sending screen colours to this output
    identify_until = 0.0
    identify_range = None
    _flash: asyncio.Task | None = None
    _ending = 0  # stop() calls in progress; they end a flash early
    _closed = False

    def pulse(self, now):
        """Brief warm highlight with smooth fade."""
        return min(1.0, max(0.0, (self.identify_until - now) * 2))

    @property
    def _flashing(self) -> bool:
        return self._flash is not None and not self._flash.done()

    def _highlighting(self) -> float:
        return 0.0 if self._ending else self.pulse(time.monotonic())

    async def flash(self, channels: set[int] | None = None) -> None:
        """Show the highlight while nothing is being sent. Afterwards the light goes back to what it was doing."""
        if not (self._flashing or self._ending or self._closed):
            self._flash = asyncio.get_running_loop().create_task(self._flash_until_done())

    async def _flash_until_done(self) -> None:
        try:
            await self._run_flash()
            while self._highlighting() and not self.live:  # tapped again while the light was being put back
                await self._run_flash()
        except Exception:  # noqa: BLE001 - nobody waits for this task
            _LOGGER.exception("Could not identify %s", self.title)

    async def _run_flash(self) -> None:
        raise NotImplementedError

    def update(self, zones, cols: int, rows: int, brightness: float, live: bool) -> None:  # noqa: ANN001
        raise NotImplementedError

    async def stop(self) -> None:
        """Release the lights (output may be resumed later). A flash ends and puts its light back first."""
        self._ending += 1
        try:
            if self._flashing:
                await asyncio.wait({self._flash})
                self.identify_until = 0.0
            await self._release()
        finally:
            self._ending -= 1

    async def _release(self) -> None:
        return None

    def close(self) -> None:
        """Free resources at unload, after stop()."""
        self._closed = True


class WledOutput(OutputBase):
    """DDP to a WLED controller (port 4048)."""

    def __init__(self, subentry_id: str, title: str, host: str, led_count: int, mapper) -> None:  # noqa: ANN001
        super().__init__(subentry_id, title)
        self.host = host
        self.led_count = led_count
        self.mapper = mapper
        self._seq = 0
        self._tx = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        self._tx.setblocking(False)

    def update(self, zones, cols, rows, brightness, live) -> None:  # noqa: ANN001
        if not live:
            return  # WLED falls back to its own effect after its realtime timeout
        data = (self.room or self.mapper).render(zones, cols, rows, brightness)
        if pulse := self.pulse(time.monotonic()):
            data = self._highlight(data, brightness * pulse)
        self._send(data)

    def _highlight(self, data: bytes, brightness: float) -> bytearray:
        data = bytearray(data)
        first, last = self.identify_range or (0, self.led_count - 1)
        pixel = bytes(int(v * brightness) for v in HIGHLIGHT)
        for i in range(max(0, first), min(self.led_count, last+1)):
            if getattr(self, "check_section", False):
                colour = (255,255,255) if i == first else (255,100,0) if i == last else (0,240,170)
                data[3*i:3*i+3] = bytes(int(v * brightness) for v in colour)
            else:
                data[3*i:3*i+3] = pixel
        return data

    async def _run_flash(self) -> None:
        black = bytes(self.led_count * 3)
        while not self.live:
            pulse = self._highlighting()
            self._send(self._highlight(black, (self.brightness or 100) / 100 * pulse) if pulse else black)
            if not pulse:
                return  # without new frames WLED returns to its own state, on or off, after its realtime timeout
            await asyncio.sleep(1 / FPS)

    def _send(self, data: bytes) -> None:
        try:
            for offset in range(0, len(data), 1440):
                chunk = data[offset:offset + 1440]
                self._seq = self._seq % 15 + 1
                flags = 0x41 if offset + len(chunk) == len(data) else 0x40
                hdr = struct.pack(">BBBBIH", flags, self._seq, 0x01, 0x01, offset, len(chunk))
                self._tx.sendto(hdr + chunk, (self.host, DDP_PORT))
        except OSError as err:  # WLED offline, network hiccup
            _LOGGER.debug("DDP send to %s failed: %s", self.host, err)

    def close(self) -> None:
        super().close()
        self._tx.close()


class LightOutput(OutputBase):
    """Any Home Assistant colour light, driven through light.turn_on at a modest rate."""

    def __init__(self, hass: HomeAssistant, subentry_id: str, title: str, entity_ids: list[str], region: str,
                 rate: float, transition: float, restore: bool) -> None:
        super().__init__(subentry_id, title)
        self.hass = hass
        self.entity_ids = entity_ids
        self.region = region
        self.period = 1.0 / max(0.2, rate)
        self.transition = transition
        self.restore = restore
        self._cells: list[int] = []
        self._grid: tuple[int, int] | None = None
        self._active = False
        self._last_live = 0.0
        self._last_send = 0.0
        self._highlighted = False
        self._last_sent: tuple[tuple[int, int, int], int] | None = None
        self._scene = "syncbox_restore_" + subentry_id.lower()  # the lights as they were before sync or a flash
        self._settled = 0.0  # until then the scene, not the reported state, says how the lights should be
        self._back: asyncio.Task | None = None

    def _has_colour(self, entity_id: str) -> bool:
        st = self.hass.states.get(entity_id)
        modes = set(st.attributes.get("supported_color_modes") or []) if st else set()
        return bool(modes & {"hs", "xy", "rgb", "rgbw", "rgbww"}) or st is None

    def _call(self, domain: str, service: str, data: dict) -> None:
        self.hass.async_create_task(self.hass.services.async_call(domain, service, data, blocking=False))

    async def _do(self, domain: str, service: str, data: dict) -> bool:
        """Wait until the lights have obeyed, but not forever."""
        call = asyncio.ensure_future(self.hass.services.async_call(domain, service, data, blocking=True))
        call.add_done_callback(lambda c: c.cancelled() or c.exception())
        await asyncio.wait({call}, timeout=SERVICE_WAIT)
        if call.done() and not call.cancelled() and (err := call.exception()):
            _LOGGER.warning("%s: %s.%s failed: %s", self.title, domain, service, err)
            return False
        return True

    def _put_back(self) -> asyncio.Task:
        async def put_back() -> None:
            try:
                await self._do("scene", "turn_on", {"entity_id": f"scene.{self._scene}"})
            finally:
                self._settled = time.monotonic() + SETTLE

        self._settled = float("inf")
        self._back = self.hass.async_create_task(put_back())
        return self._back

    async def _run_flash(self) -> None:
        """Sync restores these lights only if the user wants that. A flash always does."""
        if self._back:
            await asyncio.wait({self._back})
        if not (self._active and self.restore) and time.monotonic() >= self._settled:
            if not await self._do("scene", "create", {"scene_id": self._scene, "snapshot_entities": self.entity_ids}):
                return
        self._active = False
        self._last_sent = None
        try:
            colour = [e for e in self.entity_ids if self._has_colour(e)]
            white = [e for e in self.entity_ids if e not in colour]
            if colour:
                await self._do("light", "turn_on", {"entity_id": colour, "rgb_color": list(HIGHLIGHT),
                                                    "brightness": 255, "transition": 0})
            if white:
                await self._do("light", "turn_on", {"entity_id": white, "brightness": 255, "transition": 0})
            self.identify_until = max(self.identify_until, time.monotonic() + IDENTIFY_FOR)
            while self._highlighting():
                await asyncio.sleep(1 / FPS)
        finally:
            await asyncio.wait({self._put_back()})

    def update(self, zones, cols, rows, brightness, live) -> None:  # noqa: ANN001
        if self._flashing:
            return  # sync starts from what the lights were doing before the flash
        now = time.monotonic()
        if not live:
            if self._active and now - self._last_live > RELEASE_AFTER:
                self._active = False
                self._last_sent = None
                if self.restore:
                    self._put_back()
            return
        if self._back and not self._back.done():
            return
        self._last_live = now
        if not self._active:
            self._active = True
            if self.restore and now >= self._settled:
                self._call("scene", "create", {"scene_id": self._scene, "snapshot_entities": self.entity_ids})
            self._settled = 0.0
        pulse = self.pulse(now)
        if pulse and self._highlighted:
            return
        if now - self._last_send < self.period and not pulse and not self._highlighted:
            return
        if self._grid != (cols, rows):
            self._cells = region_cells(self.region, cols, rows)
            self._grid = (cols, rows)
        rgb = sample_source(zones, cols, rows, self.room) if self.room else average(zones, self._cells)
        if pulse:
            rgb = HIGHLIGHT
            self._last_send = now
        if self._highlighted and not pulse:
            self._last_sent = None
        self._highlighted = bool(pulse)
        peak = max(rgb)
        norm = tuple(int(v * 255 / peak) for v in rgb) if peak > 0 else (255, 255, 255)
        bri = max(1, min(255, int(max(10, peak) * brightness)))
        if self._last_sent:
            (pc, pb) = self._last_sent
            if max(abs(a - b) for a, b in zip(norm, pc)) < 6 and abs(bri - pb) < 6 and now - self._last_send < 5:
                return
        self._last_send = now
        self._last_sent = (norm, bri)  # type: ignore[assignment]
        colour = [e for e in self.entity_ids if self._has_colour(e)]
        white = [e for e in self.entity_ids if e not in colour]
        if colour:
            self._call("light", "turn_on", {"entity_id": colour, "rgb_color": list(norm),
                                            "brightness": bri, "transition": self.transition})
        if white:  # lights without colour follow the screen's brightness only
            self._call("light", "turn_on", {"entity_id": white, "brightness": bri, "transition": self.transition})

    async def _release(self) -> None:
        self._last_sent = None
        if self._active and self.restore:
            self._put_back()
        self._active = False
        if self._back:
            await asyncio.wait({self._back})
