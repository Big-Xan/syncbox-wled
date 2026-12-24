"""Twinkly output: the tree's real-time mode, fed over UDP 7777.

Twinkly's local API (firmware 2.x, "L" family): log in with a challenge, switch
``/xled/v1/led/mode`` to ``rt``, then send frames as UDP packets
``03 <8-byte token> 00 00 <fragment> <up to 900 bytes of RGB>``. The tree stays in
real-time mode until told otherwise, so we put its previous mode back when the
screen stops. LED positions come from the tree's own 3D mapping (made in the
Twinkly app), so the tree can show the picture: x → left/right, y → height.
"""
from __future__ import annotations

import asyncio
import base64
import logging
import math
import os
import socket
import time

import aiohttp

from .outputs import HIGHLIGHT, IDENTIFY_FOR, OutputBase
from .roommap import sample, sample_cells, to_uv

_LOGGER = logging.getLogger(__name__)

PORT = 7777
FPS = 25
STOP_AFTER = 3.0      # s without screen data before the tree gets its own mode back
CHECK_EVERY = 5.0     # s between mode/token checks while streaming (other clients can take the session)
FRAGMENT = 900        # bytes of LED data per packet


class TwinklyError(Exception):
    pass


class TwinklyApi:
    def __init__(self, session: aiohttp.ClientSession, host: str) -> None:
        self._session = session
        self.host = host
        self.token: str | None = None
        self._expires = 0.0

    async def _req(self, method: str, path: str, body: dict | None = None, auth: bool = True,
                   retry: bool = True) -> dict:
        if auth and (self.token is None or time.monotonic() > self._expires):
            await self.login()
        headers = {"X-Auth-Token": self.token} if auth and self.token else {}
        async with self._session.request(method, f"http://{self.host}/xled/v1/{path}", json=body, headers=headers,
                                         timeout=aiohttp.ClientTimeout(total=5)) as r:
            if r.status == 401 and auth:
                self.token = None  # another client (e.g. HA's Twinkly integration) logged in and took the session
                if not retry:
                    raise TwinklyError("not authorised")
                data = None
            else:
                data = await r.json(content_type=None)
        if data is None:  # log in again and repeat the call once
            return await self._req(method, path, body, retry=False)
        if data.get("code") not in (None, 1000):
            raise TwinklyError(f"{path}: code {data.get('code')}")
        return data

    async def login(self) -> None:
        challenge = base64.b64encode(os.urandom(32)).decode()
        res = await self._req("POST", "login", {"challenge": challenge}, auth=False)
        self.token = res["authentication_token"]
        self._expires = time.monotonic() + int(res.get("authentication_token_expires_in", 14400)) - 300
        await self._req("POST", "verify", {"challenge-response": res["challenge-response"]}, retry=False)

    async def gestalt(self) -> dict:
        return await self._req("GET", "gestalt", auth=False)

    async def layout(self) -> list[dict]:
        return (await self._req("GET", "led/layout/full")).get("coordinates", [])

    async def mode(self) -> str:
        return (await self._req("GET", "led/mode"))["mode"]

    async def set_mode(self, mode: str) -> None:
        await self._req("POST", "led/mode", {"mode": mode})


def screen_uvs(coords: list[dict], mirror: bool) -> list[tuple[float, float]]:
    """Whole picture on the tree: x (-1..1) → left/right, y (0..1, base to top) → bottom/top."""
    out = []
    for c in coords:
        u = min(1.0, max(0.0, (float(c.get("x", 0)) + 1) / 2))
        out.append((1 - u if mirror else u, min(1.0, max(0.0, 1 - float(c.get("y", 0))))))
    return out


def side_uvs(coords: list[dict], u: float) -> list[tuple[float, float]]:
    """The screen's edge on the tree's side, top to bottom: tree top = top of that edge, base = bottom."""
    edge = 0.0 if u < 0.5 else 1.0
    return [(edge, min(1.0, max(0.0, 1 - float(c.get("y", 0))))) for c in coords]


def room_uvs(coords: list[dict], obj: dict, room: dict, height: float, mirror: bool) -> list[tuple[float, float]]:
    """The tree as a real object in the room: each LED follows the screen in its own direction."""
    from .roommap import tv_of

    a = math.radians(tv_of(room)["angle"])
    right = (math.cos(a), -math.sin(a))   # the viewer's right, facing the TV
    toward = (math.sin(a), math.cos(a))   # from the TV into the room
    radius = height * 0.3
    out = []
    for c in coords:
        x = -float(c.get("x", 0)) if mirror else float(c.get("x", 0))
        z = float(c.get("z", 0))
        p = {"x": obj["x"] + radius * (x * right[0] + z * toward[0]),
             "y": obj["y"] + radius * (x * right[1] + z * toward[1]),
             "z": float(obj.get("z", 0)) + height * float(c.get("y", 0))}
        out.append(to_uv(p, room))
    return out


class TwinklyOutput(OutputBase):
    def __init__(self, subentry_id: str, title: str, session: aiohttp.ClientSession, host: str,
                 mapping: str = "side", mirror: bool = False, height: float = 2.3) -> None:
        super().__init__(subentry_id, title)
        self.api = TwinklyApi(session, host)
        self.host = host
        self.mapping = mapping
        self.mirror = mirror
        self.height = height
        self.coords: list[dict] = []
        self.led_count = 0
        self._bpl = 3
        self._uvs: list[tuple[float, float]] | None = None
        self._uv_key = None
        self._prev_mode: str | None = None
        self._token8 = b""
        self._tx: socket.socket | None = None  # opened on first frame
        self._lock = asyncio.Lock()  # one mode change at a time, up to the tree's answer
        self._wanted = False  # sync wants the stream; a planned start checks this when its turn comes
        self._keep_rt = False  # another app already had the tree in real-time mode when it was asked to flash
        self._last_send = self._last_data = self._last_check = 0.0
        self._retry_after = 0.0
        self.active = False
        self.error: str | None = None

    # -------------------------------------------------------------- lifecycle
    async def _start(self, flash: bool = False, planned: bool = False) -> None:
        async with self._lock:
            if self.active or self._closed or (planned and not self._wanted) or (flash and self._ending):
                return  # stopped, or no longer needed, by the time it was this one's turn
            await self._take_over(flash)

    async def _take_over(self, flash: bool) -> None:
        try:
            if not self.coords:
                g = await self.api.gestalt()
                self.led_count = int(g["number_of_led"])
                self._bpl = int(g.get("bytes_per_led", 3))
                self.coords = await self.api.layout() or [
                    {"x": 0.0, "y": i / max(1, self.led_count - 1), "z": 0.0} for i in range(self.led_count)]
            mode = await self.api.mode()
            if mode != "rt":
                self._prev_mode = mode
            self._keep_rt = flash and mode == "rt"
            await self.api.set_mode("rt")
            self._token8 = base64.b64decode(self.api.token or "")[:8]
            self.active, self.error = True, None
            self._last_check = time.monotonic()
            _LOGGER.info("Twinkly %s: real-time streaming started (%d LEDs)", self.host, self.led_count)
        except (TwinklyError, aiohttp.ClientError, asyncio.TimeoutError, KeyError, ValueError) as err:
            self.error = str(err) or type(err).__name__
            self._retry_after = time.monotonic() + 15
            _LOGGER.warning("Twinkly %s: start failed: %s", self.host, self.error)

    async def _check(self) -> None:
        """Keep real-time mode (the app or HA may have changed it) and the token fresh."""
        async with self._lock:
            if not self.active:
                return
            try:
                if await self.api.mode() != "rt":
                    await self.api.set_mode("rt")
                self._token8 = base64.b64decode(self.api.token or "")[:8]
                self.error = None
            except (TwinklyError, aiohttp.ClientError, asyncio.TimeoutError) as err:
                self.error = str(err) or type(err).__name__

    async def _release(self) -> None:
        self._wanted = False
        async with self._lock:
            if not self.active:
                return
            self.active = False
            if self._keep_rt:
                return
            try:
                await self.api.set_mode(self._prev_mode or "movie")
            except (TwinklyError, aiohttp.ClientError, asyncio.TimeoutError) as err:
                _LOGGER.debug("Twinkly %s: restoring mode failed: %s", self.host, err)

    def close(self) -> None:
        super().close()
        if self._tx:
            self._tx.close()

    # -------------------------------------------------------------- frames
    def _layout_uvs(self) -> list[tuple[float, float]]:
        key = (id(self.room), len(self.coords))
        if self._uvs is None or key != self._uv_key:
            if self.mapping == "side":
                u = to_uv(self.room[0], self.room[1])[0] if self.room else 0.0
                self._uvs = side_uvs(self.coords, u)
            elif self.mapping == "room" and self.room:
                obj, room = self.room
                self._uvs = room_uvs(self.coords, obj, room, self.height, self.mirror)
            else:
                self._uvs = screen_uvs(self.coords, self.mirror)
            self._uv_key = key
        return self._uvs

    def render(self, zones, cols: int, rows: int, brightness: float) -> bytes:  # noqa: ANN001
        n = self.led_count or len(self.coords)
        cells = self.room[0].get("cells") if self.room and self.room[0].get("mapping") == "zones" else None
        if self.mapping == "light" or cells:
            if cells:
                r, g, b = sample_cells(zones, cols, rows, tuple(cells), mode=self.room[0].get("sampling", "average"))
            else:
                u, v = to_uv(self.room[0], self.room[1]) if self.room else (0.5, 0.5)
                r, g, b = sample(zones, cols, rows, u, v)
            px = bytes((min(255, int(r * brightness)), min(255, int(g * brightness)), min(255, int(b * brightness))))
            return (px + bytes(max(0, self._bpl - 3))) * n
        buf = bytearray()
        pad = bytes(max(0, self._bpl - 3))
        for u, v in self._layout_uvs():
            r, g, b = sample(zones, cols, rows, u, v)
            buf += bytes((min(255, int(r * brightness)), min(255, int(g * brightness)), min(255, int(b * brightness))))
            buf += pad
        return bytes(buf)

    def update(self, zones, cols: int, rows: int, brightness: float, live: bool) -> None:  # noqa: ANN001
        now = time.monotonic()
        loop = asyncio.get_running_loop()
        self._wanted = live
        if live:
            self._last_data = now
        elif self.active and now - self._last_data > STOP_AFTER and not self._flashing:
            if not self._lock.locked():
                loop.create_task(self._release())
            return
        if not live:
            return
        if not self.active:
            if not self._lock.locked() and now >= self._retry_after:
                loop.create_task(self._start(planned=True))
            return
        if not self._lock.locked() and now - self._last_check > CHECK_EVERY:
            self._last_check = now
            loop.create_task(self._check())
        if now - self._last_send < 1 / FPS:
            return
        self._last_send = now
        data = self.render(zones, cols, rows, brightness)
        if pulse := self.pulse(now):
            data = self._highlight(brightness * pulse)
        self._send(data)

    def _highlight(self, brightness: float) -> bytes:
        return (bytes(int(v * brightness) for v in HIGHLIGHT) + bytes(max(0, self._bpl - 3))) * (
            self.led_count or len(self.coords))

    async def _run_flash(self) -> None:
        if not self.active:
            if time.monotonic() >= self._retry_after:
                await self._start(flash=True)
            if not self.active:
                self.identify_until = 0.0  # don't keep trying a tree that doesn't answer
                return
            self.identify_until = max(self.identify_until, time.monotonic() + IDENTIFY_FOR)  # logging in took a while
        try:
            while self.active and not self.live and (pulse := self._highlighting()):
                self._last_data = time.monotonic()
                self._send(self._highlight((self.brightness or 100) / 100 * pulse))
                await asyncio.sleep(1 / FPS)
        finally:
            if not self.live:
                await self._release()

    def _send(self, data: bytes) -> None:
        if self._tx is None:
            self._tx = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
            self._tx.setblocking(False)
        try:
            for i in range(0, len(data), FRAGMENT):
                self._tx.sendto(b"\x03" + self._token8 + b"\x00\x00" + bytes((i // FRAGMENT,)) + data[i:i + FRAGMENT],
                                (self.host, PORT))
        except OSError as err:
            self.error = str(err)
