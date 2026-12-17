# Sync Box → WLED

Home Assistant integration that mirrors the live screen colours from a Tuya-based
HDMI sync box (e.g. the FancyLEDs "HDMI 2.1 Fancy Sync Box") onto any WLED strip.

> Not affiliated with FancyLEDs or Tuya. Works with their boxes by listening to the
> box's local Wi-Fi sync broadcast — no cloud account or device keys needed.

**Status:** ⚠️ experimental — tested on one box and one setup so far. Expect rough edges; reports with packet captures welcome.

## Room layout card (v0.4+)

Instead of describing outputs in screen terms, place them in the room. The integration ships a dashboard card (no separate install):

```yaml
type: custom:syncbox-room-card
```

* Top-down plan with the TV on the front wall. Set the room's width, depth and height.
* **Add to room** places each output: WLED strips as a path of corners with LED numbers at each corner (a loop setup is pre-filled), Hue lamps at their Hue-app positions, colour lights in the middle.
* Drag lamps and corners; set heights in the side panel (Floor / Table / Shelf / Ceiling presets).
* Each light follows the part of the screen in its direction: left/right picks the column, height picks the row, and on the ceiling front-to-back runs top-to-bottom of the screen.
* Colours are live while the box streams; **Test pattern** previews the mapping without a film. The mini screen shows where the selected light samples.
* **Save** applies it immediately. Outputs not placed in the room keep their configured mapping.

## Outputs (v0.3+)

The integration entry is the sync box itself. Everything it drives is an **output**, added from the integration's page with **Add WLED output**, **Add Hue entertainment area** or **Add colour lights**. Each output has its own on/off switch and brightness; the box's *Screen sync* switch, brightness, smoothing and snap apply to all of them.

**Screen grid.** The box reports a 6×4 grid of zones. Outputs map onto it with:

* regions (averaged): `all left right top bottom center top_left top_right bottom_left bottom_right`, or `c0-1 r0-3` (columns 0–1, rows 0–3);
* paths (colours run along the LEDs, WLED only): `top R>L`, `left T>B`, `bottom L>R`, `right B>T`, `row1 L>R`, `col3 T>B`.

**WLED** either as a loop around the room (4 walls) or as custom segments, one per line:

```
0-29    right B>T     # up the right of the TV
30-89   top R>L       # across the top
90-119  left T>B      # down the left
120-149 center        # solid colour, e.g. a shelf strip
```

**Hue entertainment area**: lamps follow their position in the Hue app, or override per lamp with `0=left`.

**Colour lights**: any HA light with colour, at a modest rate (default 2 Hz) through its own integration; optionally restored when sync stops.

Upgrading from 0.2 converts the existing WLED and Hue settings into outputs automatically.

## Philips Hue (optional)

Hue lamps can follow the screen too, at about 25 updates/second over the Hue Entertainment API (the same streaming the Hue Sync products use).

1. In the Hue app create an **entertainment area** with the lamps you want. Their left/right and high/low positions choose which part of the screen each follows.
2. In Home Assistant open this integration → **Configure → Philips Hue Entertainment**, enter the bridge IP, press the bridge's link button and submit, then pick the area.
3. A **Hue sync** switch appears. While syncing, the bridge locks those lamps to the stream; they return to normal a few seconds after the screen stops.

No extra libraries: the DTLS streaming client is built on `cryptography`, which Home Assistant already ships.

## How it works
When **Wi-Fi sync** is enabled in the box's app, the box broadcasts its screen
colours on UDP port 19875 (a 6 × 4 grid). This integration decodes that stream
inside Home Assistant and sends it to WLED over DDP at 40 fps, mapping the screen
edges onto an LED loop around the room (front wall = top of screen, side walls =
screen sides, back wall = bottom).

## Entities
- Screen sync (switch), Brightness, Smoothing, Snap threshold (numbers)
- Streaming (binary sensor)
- Screen colour / left / right (sensors with `rgb_norm` + `brightness` attributes for driving other lights)
- Update rate (diagnostic)

## Install
Add this repository as a custom integration, restart Home Assistant, then
**Settings → Devices & services → Add integration → Sync Box → WLED**.

## Protocol notes
See `custom_components/syncbox_wled/protocol.py`.

## Development
```
pytest            # unit tests (any Python 3.12+)
# full HA tests need Python 3.14 + pytest-homeassistant-custom-component
```
