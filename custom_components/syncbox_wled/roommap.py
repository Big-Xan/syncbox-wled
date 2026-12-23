"""Room model: where lights physically are -> which part of the screen they follow. No HA imports.

Coordinates are metres, viewed from above (the plan's top edge is called "front"; the TV may be on any wall):

    x  0 = left wall ... width = right wall   (left/right as seen facing the TV)
    y  0 = front (TV) wall ... depth = back wall
    z  0 = floor ... height = ceiling

Projection onto the screen (u = 0 left .. 1 right, v = 0 top .. 1 bottom):

    The TV can be anywhere, at any angle ("tv": {"x", "y", "angle", "width"}); everything is seen by
    someone facing it: along = sideways from the TV centre, away = distance in front of it.
    u = 0.5 + along / (2 * furthest room corner sideways)
    v = 1 - z / height                    for anything on/near the floor or walls
    v = away / furthest corner in front    for objects on the ceiling (z >= 85% of height):
                                          front of the ceiling = top of the screen,
                                          back of the ceiling = bottom.

Room JSON (stored per sync box):

    {"width": 5, "depth": 4, "height": 2.5,
     "objects": [
        {"id": "...", "output": "<subentry_id>", "kind": "point", "channel": null, "x":..,"y":..,"z":..},
        {"id": "...", "output": "<subentry_id>", "kind": "path", "closed": true, "close_led": 276,
         "points": [{"x":..,"y":..,"z":..,"led":0}, {...,"led":93}, ...]}],
     "tv": {"x": 2.5, "y": 0, "angle": 0, "width": 1.4}}

A closed path runs back from its last corner to the first; ``close_led`` is the LED
number where it arrives back at the first corner.

A Hue output has one point per entertainment channel ("channel": <id>); a light
output one point; a WLED output one or more paths (LEDs between two vertices are
spread evenly along the segment).
"""
from __future__ import annotations

from dataclasses import dataclass

from .regions import parse_segments, path_cells, region_cells

CEILING_FRACTION = 0.85


import math

WALLS = ("front", "right", "back", "left")


def tv_of(room: dict) -> dict:
    """TV as {x, y, angle, width}.

    x/y = centre of the screen on the plan; angle = direction the screen faces, in degrees:
    0 faces from the front (plan top) wall into the room, 90 faces right (TV on the left wall),
    180 faces the front wall, 270 faces left. A corner TV is e.g. 45.
    Older layouts stored {"wall", "pos"} (v0.4.4) or {"x"} on the front wall (v0.4.2); both still load.
    """
    w, d = float(room["width"]), float(room["depth"])
    t = room.get("tv") or {}
    width = float(t.get("width", min(w * 0.4, 1.6)))
    if "angle" in t and "y" in t:
        return {"x": float(t["x"]), "y": float(t["y"]), "angle": float(t["angle"]) % 360, "width": width}
    wall = t.get("wall", "front")
    length = w if wall in ("front", "back") else d
    pos = float(t.get("pos", t.get("x", length / 2)))
    x, y, ang = {"front": (pos, 0.0, 0.0), "back": (w - pos, d, 180.0),
                 "left": (0.0, d - pos, 90.0), "right": (w, pos, 270.0)}.get(wall, (pos, 0.0, 0.0))
    return {"x": x, "y": y, "angle": ang, "width": width}


def _frame(room: dict) -> tuple[float, float, tuple[float, float], tuple[float, float]]:
    t = tv_of(room)
    a = math.radians(t["angle"])
    facing = (math.sin(a), math.cos(a))      # out of the screen, into the room
    right = (math.cos(a), -math.sin(a))      # viewer's right while facing the TV
    return t["x"], t["y"], facing, right


def to_local(p: dict, room: dict) -> tuple[float, float]:
    """(along, away) as seen by someone facing the TV: along = to the right of the TV centre, away = in front of it."""
    tx, ty, f, r = _frame(room)
    dx, dy = float(p["x"]) - tx, float(p["y"]) - ty
    along, away = dx * r[0] + dy * r[1], dx * f[0] + dy * f[1]
    if seat := room.get("viewer"):
        sx, sy = seat["x"] - tx, seat["y"] - ty
        distance = sx * f[0] + sy * f[1]
        if distance > 0.05:
            along -= (sx * r[0] + sy * r[1]) * min(1, max(0, away / distance))
    return along, away


def _extent(room: dict) -> tuple[float, float]:
    """(half-width, depth) of the room as seen from the TV: furthest corner sideways and in front."""
    w, d = float(room["width"]), float(room["depth"])
    corners = room.get("walls") or [{"x": x, "y": y} for x in (0.0, w) for y in (0.0, d)]
    loc = [to_local(p, room) for p in corners]
    return max(max(abs(a) for a, _ in loc), 1e-6), max(max(b for _, b in loc), 1e-6)


def to_uv(p: dict, room: dict, extent: tuple[float, float] | None = None) -> tuple[float, float]:
    h = float(room["height"])
    along, away = to_local(p, room)
    half, depth = extent or _extent(room)
    u = min(1.0, max(0.0, 0.5 + along / (2 * half)))
    z = float(p.get("z", 0))
    v = max(0.0, away) / depth if z >= CEILING_FRACTION * h else 1.0 - z / h
    return u, min(1.0, max(0.0, v))


def validate_plan(room: dict) -> None:
    """A connected wall chain closes from its final point to the first."""
    tv = room.get("tv") or {}
    if "bottom" in tv and not 0 <= tv["bottom"] + tv["width"] * 9 / 16 <= room["height"] + 1e-6:
        raise ValueError("The TV must fit between the floor and ceiling.")
    walls = room.get("walls", [])
    points = walls + ([room["viewer"]] if room.get("viewer") else [])
    if any(not (0 <= p["x"] <= room["width"] and 0 <= p["y"] <= room["depth"]) for p in points):
        raise ValueError("Keep the walls and viewing position inside the plan.")
    if walls:
        edges = list(zip(walls, walls[1:] + walls[:1]))
        if any(a == b for a, b in edges) or abs(sum(a["x"] * b["y"] - b["x"] * a["y"] for a, b in edges)) < 0.02:
            raise ValueError("Draw a closed room with at least three distinct corners.")


@dataclass(frozen=True)
class CellMix:
    cells: tuple[int, ...]
    blend: float | None = None
    mode: str = "average"


def ring_source(cells, index, count, ring):
    """Turn from 12 o'clock, clockwise. Return to the first sample at the seam."""
    origin = ring["start"] / 360
    if ring.get("frame"):
        side = ring["width"] / (2 * (ring["width"] + ring["depth"]))
        origin = [0, side, .5, .5+side][int(ring["start"] / 90) % 4]
    direction = -1 if ring["reverse"] else 1
    phase = (origin + direction * index / count) % 1
    # Use calibrated corner LEDs for both the perimeter and mirrored gradients.
    if ring.get("frame") and (marks := ring.get("breaks")):
        boundaries = [n - marks[0] for n in marks] + [count]
        i = next(i for i in range(4) if index < boundaries[i+1])
        corner = (int(ring["start"]/90) + direction*i) % 4
        frac = (index-boundaries[i]) / max(1, boundaries[i+1]-boundaries[i])
        length = side if (corner % 2 == 0) == (direction == 1) else .5-side
        phase = ([0, side, .5, .5+side][corner] + direction*frac*length) % 1
    if ring["axis"] == "around":
        cycle = [*cells, cells[0]]
        return gradient(cycle, phase, 2, downsample=False)
    if ring.get("frame"):
        t = phase if phase < .5 else .5+side-phase
        if ring["axis"] == "vertical":
            distance = min(1, max(0, (min(phase, 1+side-phase) - side) / (.5-side)))
        else:
            distance = min(1, max(0, t / side)) if phase < .5+side else 0
        return gradient(cells, round(distance, 12), 2, downsample=False)
    offset = .75 if ring["axis"] == "horizontal" else 0
    distance = abs((phase - offset + .5) % 1 - .5) * 2
    return gradient(cells, distance, 2, downsample=False)


def choose_colour(values, mode):
    if mode == "brightest":
        return max(values, key=lambda c: .2126*c[0]+.7152*c[1]+.0722*c[2])
    if mode == "vibrant":
        return max(values, key=lambda c: max(c)-min(c))
    if mode == "dominant":
        # A representative actual sample near the largest colour cluster.
        return min(values, key=lambda c: sum(sum(abs(a-b) for a,b in zip(c,v)) for v in values))
    return tuple(sum(c) / len(values) for c in zip(*values))


def gradient(cells, index: int, count: int, *, downsample=True) -> CellMix:
    """Follow the selected order, blending between neighbours with no intermediate grid cells."""
    if downsample and count < len(cells):
        # Short Hue strips still represent every selected screen cell.
        return CellMix(tuple(cells[index * len(cells) // count:(index + 1) * len(cells) // count]))
    pos = index * (len(cells) - 1) / max(count - 1, 1)
    start = int(pos)
    return CellMix((cells[start], cells[min(start + 1, len(cells) - 1)]), pos - start)


def segment_plan(text: str, count: int) -> list[dict]:
    """Use the setup parser for card preview and Hue segment overrides."""
    plan = []
    for seg in parse_segments(text, count):
        cells = (path_cells if seg.is_path else region_cells)(seg.target, 6, 4)
        plan.append({"first": seg.first, "last": seg.last, "path": seg.is_path, "cells": cells})
    return plan


def strip_sources(obj: dict, room: dict, count: int) -> dict:
    if obj.get("mapping") == "advanced" and obj.get("segments"):
        result = {}
        for item in segment_plan(obj["segments"], count):
            start, end = item["first"], item["last"]
            for i in range(start, end + 1):
                result[i] = (gradient(item["cells"], i - start, end - start + 1, downsample=False)
                             if item["path"] else CellMix(tuple(item["cells"])))
        return result
    if obj.get("mapping") == "zones" and obj.get("cells"):
        return {i: gradient(obj["cells"], i, count) for i in range(count)}
    if obj.get("mapping") == "configured":
        return {}
    return {i: (u, v) for i, u, v in path_leds(path_points(obj), room)}


def source_for(obj: dict, room: dict) -> tuple | CellMix:
    """Keep UV tuples compatible with saved placements and route explicit cell sets separately."""
    if obj.get("mapping") == "zones" and obj.get("cells"):
        return CellMix(tuple(obj["cells"]), mode=obj.get("sampling", "average"))
    return to_uv(obj, room)


def sample_cells(zones, cols: int, rows: int, cells: tuple, blend=None, mode="average") -> tuple:
    """Equal-weight average of selected 6×4 cells, sampled at their centres on other grids."""
    if (cols, rows) == (6, 4):
        values = [zones[i] for i in cells]
    else:
        values = [sample(zones, cols, rows, (i % 6 + 0.5) / 6, (i // 6 + 0.5) / 4) for i in cells]
    if blend is not None:
        return tuple(a * (1 - blend) + b * blend for a, b in zip(*values))
    return choose_colour(values, mode)


def sample_source(zones, cols: int, rows: int, source: tuple | CellMix) -> tuple:
    if isinstance(source, CellMix):
        if source.blend is not None and (cols, rows) == (6, 4):
            a, b = source.cells
            t = source.blend
            return tuple(zones[a][i] * (1 - t) + zones[b][i] * t for i in range(3))
        return sample_cells(zones, cols, rows, source.cells, source.blend, source.mode)
    return sample(zones, cols, rows, *source)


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


def path_points(obj: dict) -> list[dict]:
    """Corners in travel order; a closed loop gets its first corner repeated at close_led."""
    pts = list(obj.get("points", []))
    if obj.get("closed") and len(pts) >= 2 and obj.get("close_led") is not None:
        pts.append({**pts[0], "led": int(obj["close_led"])})
    return pts


def path_leds(points: list[dict], room: dict, cells: list[int] | None = None) -> list[tuple]:
    """(led, u, v) for every LED covered by a path (pass path_points(obj) for closed loops)."""
    if cells:
        first, last = min(p["led"] for p in points), max(p["led"] for p in points)
        return [(i, gradient(cells, i - first, last - first + 1), None) for i in range(first, last + 1)]
    out: dict[int, tuple[float, float]] = {}
    extent = _extent(room)
    for a, b in zip(points, points[1:]):
        la, lb = int(a["led"]), int(b["led"])
        if la == lb:
            out[la] = to_uv(a, room, extent)
            continue
        step = 1 if lb > la else -1
        n = abs(lb - la)
        for k in range(n + 1):
            t = k / n
            p = {key: float(a[key]) + (float(b[key]) - float(a[key])) * t for key in ("x", "y", "z")}
            out[la + k * step] = to_uv(p, room, extent)
    return [(led, u, v) for led, (u, v) in sorted(out.items())]


def objects_for(room: dict | None, output_id: str) -> list[dict]:
    if not room:
        return []
    return [o for o in room.get("objects", []) if o.get("output") == output_id]


class RoomRenderer:
    """WLED renderer from room paths (same render() signature as the other mappers)."""

    def __init__(self, leds: list[tuple], led_count: int, fallback=None) -> None:
        self.leds = [(i, u, v) for i, u, v in leds if 0 <= i < led_count]
        self.led_count = led_count
        self.fallback = fallback if len({i for i, _, _ in self.leds}) < led_count else None

    def render(self, zones, cols: int, rows: int, brightness: float = 1.0) -> bytes:  # noqa: ANN001
        out = (bytearray(self.fallback.render(zones, cols, rows, brightness)) if self.fallback
               else bytearray(self.led_count * 3))
        for i, u, v in self.leds:
            if v is None:
                r, g, b = sample_source(zones, cols, rows, u)
            else:
                r, g, b = sample(zones, cols, rows, u, v)
            out[i * 3] = min(255, int(r * brightness))
            out[i * 3 + 1] = min(255, int(g * brightness))
            out[i * 3 + 2] = min(255, int(b * brightness))
        return bytes(out)


def loop_object(layout, room: dict) -> dict:  # noqa: ANN001
    """Seed a closed ceiling loop (4 corners) from a v0.2-style loop layout."""
    pts = loop_points(layout, room)
    return {"kind": "path", "closed": True, "close_led": pts[-1]["led"], "points": pts[:-1]}


def loop_points(layout, room: dict) -> list[dict]:  # noqa: ANN001
    """Ceiling path from a v0.2-style loop layout (5 points, last = first corner)."""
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
