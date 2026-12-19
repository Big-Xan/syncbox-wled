# Sync Box → WLED

[![Validate](https://github.com/jkomaha/syncbox-wled/actions/workflows/validate.yml/badge.svg)](https://github.com/jkomaha/syncbox-wled/actions/workflows/validate.yml)
[![Release](https://img.shields.io/github/v/release/jkomaha/syncbox-wled)](https://github.com/jkomaha/syncbox-wled/releases)

A Home Assistant integration that takes the live screen colours from a Tuya-based HDMI sync box
(such as the FancyLEDs "HDMI 2.1 Fancy Sync Box") and puts them on the rest of the room:
WLED strips, Philips Hue lamps and any colour light Home Assistant can control.

![Room layout card](docs/images/room-card.png)

* **Local only.** The box broadcasts its screen colours on your Wi-Fi; the integration listens.
  No cloud account, Tuya keys or box changes.
* **WLED at 40 fps** over DDP, as a loop around the room or custom segments.
* **Hue Entertainment at ~25 Hz**, the same streaming the Hue Sync products use.
* **Twinkly** trees and strings in real-time mode, using their 3D LED mapping.
* **Any other colour light** at a gentler rate, restored when the film stops.
* **A room layout card**: draw the room, place the TV and the lights, and each light follows the
  part of the screen in its direction.

> Not affiliated with FancyLEDs, Tuya or Signify. **Status:** experimental. Tested with one box model so far;
> reports and packet captures from other boxes are welcome.

## Install

**Home Assistant Marketplace / HACS:** add `https://github.com/jkomaha/syncbox-wled` as a custom
repository (type *Integration*), install **Sync Box → WLED**, and restart Home Assistant.

**Manual:** download `syncbox_wled.zip` from the [latest release](https://github.com/jkomaha/syncbox-wled/releases/latest),
unzip it into `config/custom_components/syncbox_wled/` and restart.

Then **Settings → Devices & services → Add integration → Sync Box → WLED**.

## Quick start

1. In the box's own app, turn on **Wi-Fi sync**. The box and Home Assistant must be on the same network
   (the colours are a local broadcast).
2. Add the integration. It shows **Streaming** as soon as the box sends colours.
3. Add outputs on the integration page: **Add WLED output**, **Add Hue entertainment area**,
   **Add Twinkly lights** or **Add colour lights**.
4. Optional: add the room card to a dashboard and place the lights in your room.

```yaml
type: custom:syncbox-room-card
```

## Documentation

| | |
|---|---|
| [Setup](docs/setup.md) | Requirements, the box's app, adding the integration |
| [Outputs](docs/outputs.md) | WLED loops and segments, Hue, colour lights, entities |
| [Room layout card](docs/room-card.md) | Placing the TV and lights; how positions map to the screen |
| [Troubleshooting](docs/troubleshooting.md) | No data, lag, lights not following, Wi-Fi tips |
| [Protocol](docs/protocol.md) | The box's broadcast format, for porting to other boxes |
| [Development](docs/development.md) | Tests, the card test page, releasing |

[Changelog](CHANGELOG.md) · [MIT licence](LICENSE)
