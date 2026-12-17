"""Room model: where lights physically are -> which part of the screen they follow. No HA imports.

Coordinates are metres, viewed from above with the TV on the front wall:

    x  0 = left wall ... width = right wall   (left/right as seen facing the TV)
    y  0 = front (TV) wall ... depth = back wall
    z  0 = floor ... height = ceiling

Projection onto the screen (u = 0 left .. 1 right, v = 0 top .. 1 bottom):

    u = x / width
    v = 1 - z / height                    for anything on/near the floor or walls
    v = y / depth                         for objects on the ceiling (z >= 85% of height):
                                          front of the ceiling = top of the screen,
                                          back of the ceiling = bottom.

Room JSON (stored per sync box):

    {"width": 5, "depth": 4, "height": 2.5,
     "objects": [
        {"id": "...", "output": "<subentry_id>", "kind": "point", "channel": null, "x":..,"y":..,"z":..},
        {"id": "...", "output": "<subentry_id>", "kind": "path",
         "points": [{"x":..,"y":..,"z":..,"led":0}, {...,"led":93}, ...]}]}

A Hue output has one point per entertainment channel ("channel": <id>); a light
output one point; a WLED output one or more paths (LEDs between two vertices are
spread evenly along the segment).
"""
from __future__ import annotations

CEILING_FRACTION = 0.85


def to_uv(p: dict, room: dict) -> tuple[float, float]:
    w, d, h = float(room["width"]), float(room["depth"]), float(room["height"])
    u = min(1.0, max(0.0, float(p["x"]) / w))
    z = float(p.get("z", 0))
    if z >= CEILING_FRACTION * h:
        v = float(p["y"]) / d
    else:
        v = 1.0 - z / h
    return u, min(1.0, max(0.0, v))


def sample(zones, cols: int, rows: int, u: float, v: float) -> tuple[float, float, float]:  # noqa: ANN001
    """Bilinear sample between zone centres."""
    fx = min(max(u * cols - 0.5, 0.0), cols - 1.0)
    fy = min(max(v * rows - 0.5, 0.0), rows - 1.0)
    c0, r0 = int(fx), int(fy)
    c1, r1 = min(c0 + 1, cols - 1), min(r0 + 1, rows - 1)
    tx, ty = fx - c0, fy - r0
    a, b = zones[r0 * cols + c0], zones[r0 * cols + c1]
    c, d = zones[r1 * cols + c0], zones[r1 * cols + c1]
    return tuple(
        (a[i] * (1 - tx) + b[i] * tx) * (1 - ty) + (c[i] * (1 - tx) + d[i] * tx) * ty for i in range(3)
    )  # type: ignore[return-value]


def path_leds(points: list[dict], room: dict) -> list[tuple[int, float, float]]:
    """(led, u, v) for every LED covered by a path."""
    out: dict[int, tuple[float, float]] = {}
    for a, b in zip(points, points[1:]):
        la, lb = int(a["led"]), int(b["led"])
        if la == lb:
            out[la] = to_uv(a, room)
            continue
        step = 1 if lb > la else -1
        n = abs(lb - la)
        for k in range(n + 1):
            t = k / n
            p = {key: float(a[key]) + (float(b[key]) - float(a[key])) * t for key in ("x", "y", "z")}
            out[la + k * step] = to_uv(p, room)
    return [(led, u, v) for led, (u, v) in sorted(out.items())]


def objects_for(room: dict | None, output_id: str) -> list[dict]:
    if not room:
        return []
    return [o for o in room.get("objects", []) if o.get("output") == output_id]


class RoomRenderer:
    """WLED renderer from room paths (same render() signature as the other mappers)."""

    def __init__(self, leds: list[tuple[int, float, float]], led_count: int) -> None:
        self.leds = [(i, u, v) for i, u, v in leds if 0 <= i < led_count]
        self.led_count = led_count

    def render(self, zones, cols: int, rows: int, brightness: float = 1.0) -> bytes:  # noqa: ANN001
        out = bytearray(self.led_count * 3)
        for i, u, v in self.leds:
            r, g, b = sample(zones, cols, rows, u, v)
            out[i * 3] = min(255, int(r * brightness))
            out[i * 3 + 1] = min(255, int(g * brightness))
            out[i * 3 + 2] = min(255, int(b * brightness))
        return bytes(out)


def loop_points(layout, room: dict) -> list[dict]:  # noqa: ANN001
    """Seed a ceiling path from a v0.2-style loop layout (corners at ceiling height)."""
    w, d, h = float(room["width"]), float(room["depth"]), float(room["height"])
    xyz = {"front_right": (w, 0.0), "front_left": (0.0, 0.0), "back_left": (0.0, d), "back_right": (w, d)}
    pts, led = [], layout.offset
    path = layout.corner_path()
    for i, corner in enumerate(path):
        x, y = xyz[corner]
        pts.append({"x": x, "y": y, "z": h, "led": led})
        if i < 4:
            led += layout.side_lengths[i]
    return pts
