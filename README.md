# Sync Box → WLED

[![Validate](https://github.com/jkomaha/syncbox-wled/actions/workflows/validate.yml/badge.svg)](https://github.com/jkomaha/syncbox-wled/actions/workflows/validate.yml)
[![Release](https://img.shields.io/github/v/release/jkomaha/syncbox-wled)](https://github.com/jkomaha/syncbox-wled/releases)

Bring the colours on your TV to the rest of the room. This Home Assistant integration listens
to a Tuya-based HDMI sync box and sends its screen colours to WLED strips, Philips Hue lamps,
Twinkly lights and other colour lights in Home Assistant.

The box broadcasts a 6 × 4 grid of colours over Wi-Fi. The integration reads it locally, without
a Tuya account, device keys or changes to the box. Individual light integrations may have their
own requirements.

![A lamp beside the sofa follows two selected screen zones in the room card’s Height view](docs/images/room-card.png)

*The room card with simulated lights. Select a lamp to see which part of the picture it follows.*

**[Install](#install) · [Quick start](#quick-start) · [Room card tutorial](docs/room-card.md) · [Changes](CHANGELOG.md)**

> **Experimental.** Tested with the FancyLEDs HDMI 2.1 Fancy Sync Box. Reports and packet
> captures from other models are welcome. This project is independent of FancyLEDs, Tuya and Signify.

## Choose your lights

| Output | How it follows the picture |
| --- | --- |
| [WLED](docs/outputs.md#wled) | Stream over DDP at 40 fps. Map a room loop, a TV frame or individual LED ranges. |
| [Philips Hue](docs/outputs.md#philips-hue-entertainment-area) | Stream to an Entertainment area at about 25 Hz. Use bridge positions or choose zones in the card. |
| [Twinkly](docs/outputs.md#twinkly) | Use the string’s 3D map to show a screen edge or the whole picture. |
| [Other colour lights](docs/outputs.md#colour-lights) | Set a slower update rate and optionally restore the previous state when sync stops. |

## Install

**HACS** — Add `https://github.com/jkomaha/syncbox-wled` as a custom repository of type
*Integration*. Install **Sync Box → WLED** and restart Home Assistant.

**Manual install** — Download `syncbox_wled.zip` from the [latest release](https://github.com/jkomaha/syncbox-wled/releases/latest).
Extract it so the manifest is at `config/custom_components/syncbox_wled/manifest.json` and restart Home Assistant.

> **Testing this branch?** The screenshots and layout tools here cover the unreleased 0.6.4 beta.
> The release links above point to published builds. To test this branch, back up Home Assistant,
> copy its `custom_components/syncbox_wled` directory into `config/custom_components/`, restart
> and refresh the dashboard. Keep your existing integration entries.

## Quick start

1. Turn on **Wi-Fi sync** in the box’s app and play something colourful. Keep Home Assistant
   and the box on the same subnet.
2. Open **Settings → Devices & services → Add integration → Sync Box → WLED**.
   Give the box a name. For [multiple boxes](docs/setup.md), reserve a different IPv4 address
   for each one and assign each entry its own lights.
3. Check **Streaming** and **Update rate** on the box device. These show that colours are
   arriving. **Screen sync** is the separate switch that drives the lights.
4. Add one [output](docs/outputs.md) on the integration page. Turn on **Screen sync** and
   the output’s **Sync** switch. Check that the light follows the picture.

## Make your first layout

In dashboard edit mode, choose **Add card → Sync Box room layout** and select your box.
The card is included with the integration. For a manual dashboard, use this YAML.

```yaml
type: custom:syncbox-room-card
```

1. Open **Guided setup**. On a phone, open **Room tools** first. Place a light from
   **Add lights → Already connected** and adjust its **Height**.
2. In **Screen mapping**, try **Screen zones** and tap a colour in the grid. The rainbow
   stays still until you turn on **Live TV colours** while the box is syncing to video.
   Use **Brightness balance** to dim individual lights.
3. **Save this layout** stores the drawing on screen. Enter a new name such as *Movie night*
   to keep a copy, or type an existing name and confirm to overwrite it. Choose a layout from
   the list to open it. Your lights stay as they are. **Delete** asks for confirmation.
4. **Try on lights** tests the drawing for up to 30 seconds, even without edits. With no TV signal,
   you can confirm a still rainbow test. Keep the current Hue area. **Restore now** ends the test
   early. **Keep changes** or **Apply to lights** makes the layout live.

> **Using Hue?** Start in the room card, where opening a layout leaves the lights alone. The device’s
> **Hue area or layout** selector applies immediately. Switching to another plain area clears live
> placements. An unsaved plan is kept as **Previous live layout**.

The [illustrated room card guide](docs/room-card.md) covers drawing walls, mapping a strip,
balancing lights and saving a baseline.

## Documentation

| Guide | What you'll find |
|---|---|
| [Setup](docs/setup.md) | Requirements, the box's app, adding the integration |
| [Outputs](docs/outputs.md) | WLED loops and segments, Hue areas, Twinkly and colour lights |
| [Room layout card](docs/room-card.md) | Placement, screen zones, brightness, phone controls and saved layouts |
| [Troubleshooting](docs/troubleshooting.md) | No data, lag, lights not following, Wi-Fi tips |
| [Protocol](docs/protocol.md) | The box's broadcast format, for porting to other boxes |
| [Development](docs/development.md) | Tests, the card API and releases |

## A note from the room card contributor

One of my favourite parts of this project is seeing a colour from the corner of the picture
reach a light across the room. I wanted to make it easier to experiment with that moment,
keep the settings that already work and try a new idea from a phone.

This contribution is a small love letter to the project. Thank you to
[@jkomaha](https://github.com/jkomaha) for making local sync possible and to everyone
who has shared a setup, tracked down a bug or helped another person get their lights working.

[Changelog](CHANGELOG.md) · [MIT licence](LICENSE)
