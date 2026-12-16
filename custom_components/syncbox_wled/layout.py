"""Map a screen grid onto a strip of LEDs. No Home Assistant imports.

The strip is modelled as a rectangle loop around the room (e.g. a ceiling tray),
with the TV on the "front" wall. Each wall takes the matching edge of the screen:

    front wall  <- top row          left wall  <- left column
    back wall   <- bottom row       right wall <- right column

so colours run continuously around the loop. Between zone centres the colour is
linearly interpolated.
"""
from __future__ import annotations

from dataclasses import dataclass

from .protocol import RGB, Frame

CORNERS = ("front_right", "front_left", "back_left", "back_right")  # counter-clockwise looking up
DIRECTIONS = ("toward_front", "toward_side")
# toward_front: from the start corner, the strip first runs along the front/back wall
# toward_side:  ... first runs along a side wall


@dataclass(frozen=True, slots=True)
class LoopLayout:
    start_corner: str = "front_right"
    direction: str = "toward_front"
    side_lengths: tuple[int, int, int, int] = (94, 44, 95, 43)  # LEDs per side, in travel order
    offset: int = 0  # LEDs before the loop starts (left dark)

    @property
    def last_led(self) -> int:
        return self.offset + sum(self.side_lengths)

    def corner_path(self) -> list[str]:
        i = CORNERS.index(self.start_corner)
        ring = CORNERS[i:] + CORNERS[:i]
        # Counter-clockwise from front_right goes to front_left first (along the front wall).
        first_is_front_back = self.start_corner in ("front_right", "back_left")
        ccw = first_is_front_back == (self.direction == "toward_front")
        if not ccw:
            ring = (ring[0],) + tuple(reversed(ring[1:]))
        return list(ring) + [ring[0]]


def _corner_cell(corner: str, cols: int, rows: int) -> tuple[int, int]:
    return {
        "front_right": (0, cols - 1),
        "front_left": (0, 0),
        "back_left": (rows - 1, 0),
        "back_right": (rows - 1, cols - 1),
    }[corner]


def _line(a: tuple[int, int], b: tuple[int, int]) -> list[tuple[int, int]]:
    (r0, c0), (r1, c1) = a, b
    if r0 == r1:
        step = 1 if c1 >= c0 else -1
        return [(r0, c) for c in range(c0, c1 + step, step)]
    step = 1 if r1 >= r0 else -1
    return [(r, c0) for r in range(r0, r1 + step, step)]


def keyframes(layout: LoopLayout, cols: int, rows: int) -> list[tuple[float, int]]:
    """(led_position, zone_index) control points along the strip."""
    path = layout.corner_path()
    kf: list[tuple[float, int]] = []
    pos = float(layout.offset)
    for side in range(4):
        cells = _line(_corner_cell(path[side], cols, rows), _corner_cell(path[side + 1], cols, rows))
        length = layout.side_lengths[side]
        for i, (r, c) in enumerate(cells):
            kf.append((pos + length * i / max(1, len(cells) - 1), r * cols + c))
        pos += length
    return kf


class Mapper:
    """Turns smoothed zone colours into a byte buffer for the whole strip."""

    def __init__(self, layout: LoopLayout, led_count: int) -> None:
        self.layout = layout
        self.led_count = led_count
        self._kf: list[tuple[float, int]] = []
        self._grid: tuple[int, int] | None = None

    def render(self, zones: list[list[float]] | list[RGB], cols: int, rows: int, brightness: float = 1.0) -> bytes:
        if self._grid != (cols, rows):
            self._kf = keyframes(self.layout, cols, rows)
            self._grid = (cols, rows)
        out = bytearray(self.led_count * 3)
        kf = self._kf
        k = 0
        end = min(self.led_count, self.layout.last_led + 1)
        for i in range(self.layout.offset, end):
            while k < len(kf) - 2 and kf[k + 1][0] < i:
                k += 1
            (pa, za), (pb, zb) = kf[k], kf[k + 1]
            t = 0.0 if pb == pa else min(1.0, max(0.0, (i - pa) / (pb - pa)))
            a, b = zones[za], zones[zb]
            for ch in range(3):
                out[i * 3 + ch] = min(255, int((a[ch] * (1 - t) + b[ch] * t) * brightness))
        return bytes(out)


def frame_lists(frame: Frame) -> list[list[float]]:
    return [list(map(float, z)) for z in frame.zones]
