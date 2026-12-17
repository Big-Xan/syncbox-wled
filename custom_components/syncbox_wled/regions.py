"""Screen regions and strip segments. No Home Assistant imports.

The sync box reports the screen as a grid of zones (6 columns x 4 rows on the
F51). Every output maps onto that grid:

* a **region** is a block of cells whose colours are averaged (for single lamps):
  a preset name (``left``, ``top_right``, ``center`` ...) or ``c<a>-<b> r<c>-<d>``
  (zero-based, inclusive, e.g. ``c0-1 r0-3`` = the two left columns).
* a **segment** maps a range of LEDs on a strip onto either a path along one
  row/column (colours run along the LEDs) or a solid region:

      0-93    top R>L       LEDs 0..93 run along the top edge, right to left
      94-137  left T>B
      200-250 center        solid colour of the centre region
      10-40   row1 L>R      any row/column, not just the edges

  ``top``/``bottom`` = first/last row, ``left``/``right`` = first/last column,
  ``rowN`` / ``colN`` = that row/column. Arrows: ``L>R R>L T>B B>T``.
"""
from __future__ import annotations

import re
from dataclasses import dataclass

REGION_PRESETS = ("all", "left", "right", "top", "bottom", "center",
                  "top_left", "top_right", "bottom_left", "bottom_right")

_CUSTOM = re.compile(r"^c(\d+)(?:-(\d+))?\s+r(\d+)(?:-(\d+))?$")
_SEGMENT = re.compile(r"^(\d+)\s*-\s*(\d+)\s+(.+?)$")
_PATH = re.compile(r"^(top|bottom|left|right|row\d+|col\d+)\s+(L>R|R>L|T>B|B>T)$", re.I)


class LayoutError(ValueError):
    pass


def _span(a: int, b: int, n: int) -> list[int]:
    lo, hi = sorted((a, b))
    return [i for i in range(lo, hi + 1) if 0 <= i < n]


def region_cells(spec: str, cols: int, rows: int) -> list[int]:
    """Zone indices (row-major) covered by a region spec."""
    s = spec.strip().lower()
    third_c, half_r = max(1, cols // 3), max(1, rows // 2)
    boxes = {
        "all": (0, cols - 1, 0, rows - 1),
        "left": (0, 0, 0, rows - 1),
        "right": (cols - 1, cols - 1, 0, rows - 1),
        "top": (0, cols - 1, 0, 0),
        "bottom": (0, cols - 1, rows - 1, rows - 1),
        "center": (third_c, cols - 1 - third_c, rows // 4, rows - 1 - rows // 4),
        "top_left": (0, third_c - 1, 0, half_r - 1),
        "top_right": (cols - third_c, cols - 1, 0, half_r - 1),
        "bottom_left": (0, third_c - 1, rows - half_r, rows - 1),
        "bottom_right": (cols - third_c, cols - 1, rows - half_r, rows - 1),
    }
    if s in boxes:
        c0, c1, r0, r1 = boxes[s]
    elif m := _CUSTOM.match(s):
        c0, c1 = int(m[1]), int(m[2] or m[1])
        r0, r1 = int(m[3]), int(m[4] or m[3])
    else:
        raise LayoutError(f"unknown region '{spec}'")
    cells = [r * cols + c for r in _span(r0, r1, rows) for c in _span(c0, c1, cols)]
    if not cells:
        raise LayoutError(f"region '{spec}' is outside the {cols}x{rows} screen grid")
    return cells


def path_cells(spec: str, cols: int, rows: int) -> list[int]:
    """Zone indices along one row/column, in the order the LEDs run."""
    m = _PATH.match(spec.strip())
    if not m:
        raise LayoutError(f"bad path '{spec}' (use e.g. 'top R>L' or 'col2 T>B')")
    line, arrow = m[1].lower(), m[2].upper()
    if line in ("top", "bottom") or line.startswith("row"):
        r = 0 if line == "top" else rows - 1 if line == "bottom" else int(line[3:])
        if not 0 <= r < rows or arrow not in ("L>R", "R>L"):
            raise LayoutError(f"bad path '{spec}'")
        cells = [r * cols + c for c in range(cols)]
        return cells if arrow == "L>R" else cells[::-1]
    c = 0 if line == "left" else cols - 1 if line == "right" else int(line[3:])
    if not 0 <= c < cols or arrow not in ("T>B", "B>T"):
        raise LayoutError(f"bad path '{spec}'")
    cells = [r * cols + c for r in range(rows)]
    return cells if arrow == "T>B" else cells[::-1]


@dataclass(frozen=True, slots=True)
class Segment:
    first: int
    last: int
    target: str  # a path ("top R>L") or a region ("center")

    @property
    def is_path(self) -> bool:
        return bool(_PATH.match(self.target.strip()))


def parse_segments(text: str, led_count: int, cols: int = 6, rows: int = 4) -> list[Segment]:
    """Parse one segment per line; '#' starts a comment. Validates against the grid."""
    segs: list[Segment] = []
    for n, raw in enumerate(text.splitlines(), 1):
        line = raw.split("#", 1)[0].strip()
        if not line:
            continue
        m = _SEGMENT.match(line)
        if not m:
            raise LayoutError(f"line {n}: expected '<first>-<last> <path or region>'")
        seg = Segment(int(m[1]), int(m[2]), m[3].strip())
        if seg.first > seg.last or seg.last >= led_count:
            raise LayoutError(f"line {n}: LEDs {seg.first}-{seg.last} outside 0-{led_count - 1}")
        try:
            (path_cells if seg.is_path else region_cells)(seg.target, cols, rows)
        except LayoutError as err:
            raise LayoutError(f"line {n}: {err}") from None
        segs.append(seg)
    if not segs:
        raise LayoutError("no segments")
    return segs


def average(zones, cells: list[int]) -> tuple[float, float, float]:  # noqa: ANN001
    n = len(cells)
    return tuple(sum(zones[i][ch] for i in cells) / n for ch in range(3))  # type: ignore[return-value]


class SegmentMapper:
    """Renders a list of segments into a DDP byte buffer."""

    def __init__(self, segments: list[Segment], led_count: int) -> None:
        self.segments = segments
        self.led_count = led_count
        self._grid: tuple[int, int] | None = None
        self._plan: list[tuple[Segment, bool, list[int]]] = []

    def render(self, zones, cols: int, rows: int, brightness: float = 1.0) -> bytes:  # noqa: ANN001
        if self._grid != (cols, rows):
            self._plan = [(s, s.is_path, (path_cells if s.is_path else region_cells)(s.target, cols, rows))
                          for s in self.segments]
            self._grid = (cols, rows)
        out = bytearray(self.led_count * 3)
        for seg, is_path, cells in self._plan:
            n = seg.last - seg.first
            if not is_path:
                rgb = average(zones, cells)
                px = bytes(min(255, int(v * brightness)) for v in rgb)
                for i in range(seg.first, seg.last + 1):
                    out[i * 3:i * 3 + 3] = px
                continue
            k = len(cells) - 1
            for i in range(seg.first, seg.last + 1):
                pos = (i - seg.first) / n * k if n else 0.0
                j = min(int(pos), k - 1) if k else 0
                t = pos - j if k else 0.0
                a, b = zones[cells[j]], zones[cells[min(j + 1, k)]]
                for ch in range(3):
                    out[i * 3 + ch] = min(255, int((a[ch] * (1 - t) + b[ch] * t) * brightness))
        return bytes(out)
