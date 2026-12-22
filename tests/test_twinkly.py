"""Twinkly mapping and packets (no network)."""
import base64
import socket

import pytest

from custom_components.syncbox_wled import twinkly_output as tw


def test_screen_uvs_maps_x_and_height():
    coords = [{"x": -1, "y": 0, "z": 0}, {"x": 1, "y": 1, "z": 0}, {"x": 0, "y": 0.5, "z": 0}]
    assert tw.screen_uvs(coords, False) == [(0.0, 1.0), (1.0, 0.0), (0.5, 0.5)]
    assert tw.screen_uvs(coords, True)[0] == (1.0, 1.0)  # mirrored: left LED shows the right of the screen


def test_room_uvs_left_tree_samples_left_of_screen():
    room = {"width": 5, "depth": 6, "height": 2.6, "tv": {"x": 2.5, "y": 0.1, "angle": 0, "width": 1.7}}
    tree = {"x": 0.5, "y": 0.8, "z": 0}  # left of the plan = left when facing the TV
    uvs = tw.room_uvs([{"x": 0, "y": 0.1, "z": 0}, {"x": 0, "y": 0.9, "z": 0}], tree, room, 2.3, False)
    (u0, v0), (u1, v1) = uvs
    assert u0 < 0.3 and v1 < v0  # on the left; the top of the tree samples higher on the screen


async def test_render_and_packets(monkeypatch):
    out = tw.TwinklyOutput("s", "Tree", session=None, host="127.0.0.1", mapping="screen")
    out.coords = [{"x": -1, "y": 0, "z": 0}] * 400 + [{"x": 1, "y": 1, "z": 0}] * 400
    out.led_count, out.active = 800, True
    out._token8 = base64.b64decode(base64.b64encode(b"12345678abc"))[:8]
    zones = [(255, 0, 0)] * 24
    data = out.render(zones, 6, 4, 1.0)
    assert len(data) == 2400 and data[:3] == bytes((255, 0, 0))
    sent = []
    monkeypatch.setattr(out, "_tx", type("S", (), {"sendto": lambda self, b, a: sent.append(b), "close": lambda self: None})())
    out._last_check = 1e18  # no mode check task in this test
    out.update(zones, 6, 4, 1.0, True)
    assert [p[11] for p in sent] == [0, 1, 2]  # 2400 bytes -> 3 fragments of <=900
    assert all(p[:9] == b"\x03" + b"12345678" for p in sent) and len(sent[0]) == 12 + 900


def test_light_mapping_whole_tree_one_colour_from_its_place():
    room = {"width": 5, "depth": 6, "height": 2.6, "tv": {"x": 2.5, "y": 0.1, "angle": 0, "width": 1.7}}
    zones = [(0, 0, 255) if c < 3 else (255, 0, 0) for r in range(4) for c in range(6)]  # left blue, right red
    out = tw.TwinklyOutput("s", "Tree", session=None, host="127.0.0.1", mapping="light")
    out.coords, out.led_count = [{"x": -1, "y": 0, "z": 0}, {"x": 1, "y": 1, "z": 0}], 2
    out.room = ({"x": 0.3, "y": 1.0, "z": 0.5}, room)  # left side of the room
    data = out.render(zones, 6, 4, 1.0)
    assert data[:3] == data[3:6] and data[2] > 200 and data[0] < 50  # both LEDs blue


def test_side_mapping_follows_the_edge_top_to_bottom():
    room = {"width": 5, "depth": 6, "height": 2.6, "tv": {"x": 2.5, "y": 0.1, "angle": 0, "width": 1.7}}
    # left column: red at the top, blue at the bottom; everything else green
    zones = [((255, 0, 0) if r == 0 else (0, 0, 255) if r == 3 else (0, 255, 0)) if c == 0 else (0, 255, 0)
             for r in range(4) for c in range(6)]
    out = tw.TwinklyOutput("s", "Tree", session=None, host="127.0.0.1")  # default mapping: side
    out.coords, out.led_count = [{"x": 0, "y": 0, "z": 0}, {"x": 0, "y": 1, "z": 0}], 2
    out.room = ({"x": 0.4, "y": 1.0, "z": 0}, room)  # left of the TV
    data = out.render(zones, 6, 4, 1.0)
    assert data[:3] == bytes((0, 0, 255)) and data[3:6] == bytes((255, 0, 0))  # base blue, top red


class _Tree:
    """Fake Twinkly: only the newest login is valid; ``refuse`` rejects every token."""

    def __init__(self):
        self.logins, self.valid, self.refuse, self.led_mode = 0, None, False, "movie"

    def request(self, method, url, json=None, headers=None, timeout=None):
        path, token = url.split("/v1/")[1], (headers or {}).get("X-Auth-Token")
        status, body = 200, {"code": 1000}
        if path == "login":
            self.logins += 1
            self.valid = f"token{self.logins}xx"
            body = {"authentication_token": self.valid, "challenge-response": "x", "code": 1000}
        elif token != self.valid or self.refuse:
            status = 401
        elif path == "led/mode" and method == "POST":
            self.led_mode = json["mode"]
        elif path == "led/mode":
            body = {"mode": self.led_mode, "code": 1000}

        class Resp:
            async def __aenter__(self):
                self.status = status
                return self

            async def __aexit__(self, *a):
                return False

            async def json(self, content_type=None):
                return body
        return Resp()


async def test_start_logs_in_again_when_another_client_took_the_session():
    tree = _Tree()
    out = tw.TwinklyOutput("s", "Tree", session=tree, host="127.0.0.1")
    out.coords, out.led_count = [{"x": 0, "y": 0, "z": 0}], 1
    await out.api.login()
    tree.valid = "someone-else"
    await out._start()
    assert out.active and out.error is None and tree.led_mode == "rt" and tree.logins == 2
    assert out._prev_mode == "movie"
    tree.valid = "someone-else"
    await out._check()
    assert out.error is None and tree.logins == 3


async def test_start_gives_up_when_login_is_always_refused():
    tree = _Tree()
    tree.refuse = True
    out = tw.TwinklyOutput("s", "Tree", session=tree, host="127.0.0.1")
    out.coords, out.led_count = [{"x": 0, "y": 0, "z": 0}], 1
    await out._start()
    assert not out.active and out.error == "not authorised" and tree.logins <= 2
