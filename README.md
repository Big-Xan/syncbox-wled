# Sync Box → WLED

Home Assistant integration that mirrors the live screen colours from a Tuya-based
HDMI sync box (e.g. the FancyLEDs "HDMI 2.1 Fancy Sync Box") onto any WLED strip.

> Not affiliated with FancyLEDs or Tuya. Works with their boxes by listening to the
> box's local Wi-Fi sync broadcast — no cloud account or device keys needed.

**Status:** ⚠️ experimental — tested on one box and one setup so far. Expect rough edges; reports with packet captures welcome.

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
