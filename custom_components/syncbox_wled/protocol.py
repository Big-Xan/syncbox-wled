"""Decoder for the Wi-Fi "sync" broadcast sent by Tuya-based HDMI sync boxes.

No Home Assistant imports here, so it can be unit-tested on its own.

Wire format (reverse-engineered from a FancyLEDs "HDMI 2.1 Fancy Sync Box", 2026-12):

    55 AA 5A  T  00  seq  len   payload...

* ``T`` is 0x51..0x58. The payload is XOR'd with a rolling key of ``L = T - 0x4E``
  bytes, and the key is simply the first ``L`` payload bytes (their plaintext is zero).
* Decoded payload: ``00 <cols> <rows> <?>`` followed by ``cols * rows`` RGB triplets,
  row-major, row 0 = top of the screen, column 0 = left of the screen.
  (Seen: ``00 06 04 06`` + 24 zones = a 6 x 4 grid.)
"""
from __future__ import annotations

from dataclasses import dataclass

PORT = 19875
MAGIC = b"\x55\xaa\x5a"
DEFAULT_COLS, DEFAULT_ROWS = 6, 4

RGB = tuple[int, int, int]


@dataclass(frozen=True, slots=True)
class Frame:
    """One decoded screen frame."""

    cols: int
    rows: int
    zones: tuple[RGB, ...]

    def zone(self, row: int, col: int) -> RGB:
        return self.zones[row * self.cols + col]

    def column(self, col: int) -> list[RGB]:
        return [self.zone(r, col) for r in range(self.rows)]

    def row(self, row: int) -> list[RGB]:
        return [self.zone(row, c) for c in range(self.cols)]


def average(colors: list[RGB] | tuple[RGB, ...]) -> RGB:
    if not colors:
        return (0, 0, 0)
    n = len(colors)
    return tuple(sum(c[i] for c in colors) // n for i in range(3))  # type: ignore[return-value]


def decode(packet: bytes) -> Frame | None:
    """Decode one UDP packet, or return None if it isn't a usable frame."""
    if len(packet) < 12 or packet[:3] != MAGIC:
        return None
    key_len = packet[3] - 0x4E
    body = packet[7:]
    if not 1 <= key_len < len(body):
        return None
    key = body[:key_len]
    data = bytes(b ^ key[i % key_len] for i, b in enumerate(body))[key_len:]
    if len(data) < 4 + 3 or data[0] != 0:
        return None

    cols, rows = data[1], data[2]
    pixels = data[4:]
    if not (1 <= cols <= 64 and 1 <= rows <= 64) or cols * rows * 3 > len(pixels):
        # Unknown header layout: fall back to the grid we know.
        cols, rows = DEFAULT_COLS, DEFAULT_ROWS
        if cols * rows * 3 > len(pixels):
            return None
    zones = tuple(
        (pixels[i], pixels[i + 1], pixels[i + 2]) for i in range(0, cols * rows * 3, 3)
    )
    return Frame(cols, rows, zones)
