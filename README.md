# Sync Box → WLED

Home Assistant integration that mirrors the live screen colours from a Tuya-based
HDMI sync box (e.g. the FancyLEDs "HDMI 2.1 Fancy Sync Box") onto any WLED strip.

> Not affiliated with FancyLEDs or Tuya. Works with their boxes by listening to the
> box's local Wi-Fi sync broadcast — no cloud account or device keys needed.

**Status:** ⚠️ experimental — tested on one box and one setup so far. Expect rough edges; reports with packet captures welcome.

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
