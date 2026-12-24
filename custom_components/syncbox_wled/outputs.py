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
from collections import deque

from homeassistant.core import Context, HomeAssistant, State, callback
from homeassistant.helpers.event import async_track_state_change_event

from .const import DDP_PORT, DOMAIN, FPS
from .regions import average, region_cells
from .roommap import sample_source

_LOGGER = logging.getLogger(__name__)

RELEASE_AFTER = 5.0  # s without screen data before plain lights are restored
IDENTIFY_FOR = 0.85  # s
SERVICE_WAIT = 5.0   # s to wait for a light that doesn't answer
HIGHLIGHT = (255, 235, 186)
COLOUR_MODES = {"hs", "xy", "rgb", "rgbw", "rgbww"}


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


RESTORE_COLOUR = {  # colour mode -> (state attribute, service field)
    "color_temp": ("color_temp_kelvin", "color_temp_kelvin"), "hs": ("hs_color", "hs_color"),
    "xy": ("xy_color", "xy_color"), "rgb": ("rgb_color", "rgb_color"), "rgbw": ("rgbw_color", "rgbw_color"),
    "rgbww": ("rgbww_color", "rgbww_color"), "white": ("brightness", "white"),
}


def _looks_like(state: State, rgb, brightness) -> bool:  # noqa: ANN001
    """Lights round what they are sent, so allow for a small difference."""
    now_rgb, now_brightness = state.attributes.get("rgb_color"), state.attributes.get("brightness")
    return ((brightness is None or now_brightness is None or abs(now_brightness - brightness) <= 5)
            and (rgb is None or now_rgb is None or max(abs(a - b) for a, b in zip(now_rgb, rgb)) <= 24))


class _Before:
    """What one lamp was doing before sync or a flash, so that it can be put back.

    A lamp may report late: the flash can show up in Home Assistant after the lamp was put back. So while a lamp seems
    to show something we sent, what it did before still counts. As soon as it reports that it is back, or anything we
    didn't send, its state is the user's again. Kept in hass.data, because a reload doesn't make a lamp report faster.
    """

    def __init__(self, hass: HomeAssistant, state: State) -> None:
        self.state = state
        self.returned = False  # we asked the lamp to go back
        self._over = False     # and it did, or someone changed it since
        self._due = 0          # how often it was asked to go back without having reported that yet
        self._was_back = True  # its last report was the state it had before
        self._contexts: set[str] = set()
        self._sent: deque = deque(maxlen=32)
        self._colour = bool(set(state.attributes.get("supported_color_modes") or []) & COLOUR_MODES)
        self.end = async_track_state_change_event(hass, state.entity_id, self._reported)

    def take(self, context: Context) -> None:
        self.returned = False
        self._contexts.add(context.id)

    def sent(self, rgb, brightness: int) -> None:  # noqa: ANN001
        self._sent.append((rgb if self._colour else None, brightness))

    def give_back(self) -> None:
        self.returned = True
        self._due += 1

    def _ours(self, state: State) -> bool:
        return state.state == "on" and (state.context.id in self._contexts
                                        or any(_looks_like(state, *look) for look in self._sent))

    def _is_back(self, state: State) -> bool:
        old = self.state
        return state.state == old.state and (state.state == "off" or _looks_like(
            state, old.attributes.get("rgb_color"), old.attributes.get("brightness")))

    def still_ours(self, state: State | None) -> bool:
        """Whether the lamp's reported state says nothing about what the user wants."""
        if self._over:
            return False
        return (not self.returned or state is None or state.state not in ("on", "off")
                or self._ours(state) or self._is_back(state))

    @callback
    def _reported(self, event) -> None:  # noqa: ANN001
        state = event.data["new_state"]
        if self._over or state is None or state.state not in ("on", "off"):
            return
        was_back, self._was_back = self._was_back, self._is_back(state)
        if self._was_back:
            if not was_back and self._due:
                self._due -= 1  # the answer to the oldest request; a newer one may still be on its way
                self._over = self.returned and not self._due
        elif not self._ours(state):
            self._over = self.returned

    def restore_call(self) -> tuple[str, dict]:
        """Not a scene: that skips a lamp whose late report makes it look as if it were back already."""
        data = {"entity_id": [self.state.entity_id]}
        if self.state.state == "off":
            return "turn_off", data
        attributes = self.state.attributes
        data |= {k: attributes[k] for k in ("brightness", "effect") if attributes.get(k) is not None}
        attribute, field = RESTORE_COLOUR.get(attributes.get("color_mode"), (None, None))
        if attributes.get(attribute) is not None:
            data[field] = attributes[attribute]
        return "turn_on", data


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
        self._store: dict[tuple[str, str], _Before] = hass.data.setdefault(f"{DOMAIN}_before", {})
        self._held: dict[str, _Before] = {}  # the lamps this output has to put back
        self._context: Context | None = None  # marks what we send, so that a lamp's late report can be recognised
        self._back: asyncio.Task | None = None

    def _has_colour(self, entity_id: str) -> bool:
        st = self.hass.states.get(entity_id)
        modes = set(st.attributes.get("supported_color_modes") or []) if st else set()
        return bool(modes & COLOUR_MODES) or st is None

    def _call(self, service: str, data: dict) -> None:
        self.hass.async_create_task(
            self.hass.services.async_call("light", service, data, blocking=False, context=self._context))

    async def _do(self, service: str, data: dict, give_up: bool = False) -> bool:
        """Wait until the light has obeyed, but not forever. True only if it did."""
        call = asyncio.ensure_future(
            self.hass.services.async_call("light", service, data, blocking=True, context=self._context))
        call.add_done_callback(lambda c: c.cancelled() or c.exception())
        await asyncio.wait({call}, timeout=SERVICE_WAIT)
        if not call.done():
            _LOGGER.debug("%s: light.%s got no answer", self.title, service)
            if give_up:
                call.cancel()  # it must not take effect after the light has been put back
            return False
        if call.cancelled():
            return False
        if err := call.exception():
            _LOGGER.warning("%s: light.%s failed: %s", self.title, service, err)
            return False
        return True

    def _lamps(self, entity_ids: list[str]) -> list[str]:
        """The lamps behind these lights. Each lamp in a group is put back, and reports, on its own."""
        lamps, todo, seen = [], list(entity_ids), set()
        while todo:
            if (entity_id := todo.pop(0)) in seen:
                continue
            seen.add(entity_id)
            state = self.hass.states.get(entity_id)
            members = [e for e in (state.attributes.get("entity_id") or [] if state else []) if e.startswith("light.")]
            todo += members
            if not members:
                lamps.append(entity_id)
        return lamps

    def _remember(self) -> None:
        """Note what the lamps are doing now, unless they may still be reporting something we sent."""
        self._context = Context()
        self._held = {}
        for entity_id in self._lamps(self.entity_ids):
            state = self.hass.states.get(entity_id)
            before = self._store.get((self.subentry_id, entity_id))
            if before is None or not before.still_ours(state):
                self._forget(entity_id)
                if state is None or state.state not in ("on", "off"):
                    continue
                before = self._store[(self.subentry_id, entity_id)] = _Before(self.hass, state)
            before.take(self._context)
            self._held[entity_id] = before

    def _forget(self, entity_id: str) -> None:
        if before := self._store.pop((self.subentry_id, entity_id), None):
            before.end()

    def _put_back(self) -> asyncio.Task:
        async def put_back() -> None:
            await asyncio.gather(*(self._do(*before.restore_call()) for before in held))

        held, self._held = list(self._held.values()), {}
        for before in held:
            before.give_back()
        self._back = self.hass.async_create_task(put_back())
        return self._back

    def _can_put_back(self, entity_id: str) -> bool:
        lamps = self._lamps([entity_id])
        gone = [e for e in lamps if (state := self.hass.states.get(e)) and state.state == "unavailable"]
        return any(e in self._held for e in lamps) and all(e in self._held or e in gone for e in lamps)

    async def _run_flash(self) -> None:
        """Sync restores these lights only if the user wants that. A flash always does."""
        if self._back:
            await asyncio.wait({self._back})
        if not (self._active and self.restore):
            self._remember()
        self._active = False
        self._last_sent = None
        try:
            calls = []
            for entity_id in filter(self._can_put_back, self.entity_ids):
                colour = {"rgb_color": list(HIGHLIGHT)} if self._has_colour(entity_id) else {}
                calls.append(self._do("turn_on", {"entity_id": [entity_id], **colour, "brightness": 255, "transition": 0},
                                      give_up=True))
            for before in self._held.values():
                before.sent(HIGHLIGHT, 255)
            if not any(await asyncio.gather(*calls)):
                self.identify_until = 0.0  # nothing flashes; another tap may try again
                return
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
            if self.restore:
                self._remember()
            else:  # these lights keep the last TV colour, so nothing older counts any more
                for entity_id in self._lamps(self.entity_ids):
                    self._forget(entity_id)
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
        for before in self._held.values():
            before.sent(norm, bri)
        if colour:
            self._call("turn_on", {"entity_id": colour, "rgb_color": list(norm),
                                   "brightness": bri, "transition": self.transition})
        if white:  # lights without colour follow the screen's brightness only
            self._call("turn_on", {"entity_id": white, "brightness": bri, "transition": self.transition})

    async def _release(self) -> None:
        self._last_sent = None
        if self._active and self.restore:
            self._put_back()
        self._active = False
        if self._back:
            await asyncio.wait({self._back})
