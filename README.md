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

**[What's new](#whats-new-in-064) · [Install](#install) · [Quick start](#quick-start) · [Room card tutorial](docs/room-card.md) · [Changes](CHANGELOG.md)**

> **Experimental.** Tested with the FancyLEDs HDMI 2.1 Fancy Sync Box. Reports and packet
> captures from other models are welcome. This project is independent of FancyLEDs, Tuya and Signify.

## What's new in 0.6.4

The biggest update so far, and a community contribution by
[@Big-Xan](https://github.com/Big-Xan): **about 7,500 new lines of code, tests and guides across 46 files**.
It rebuilds the room card and adds saved layouts, support for several boxes and illustrated guides.
The project now has **167 automated tests**, up from 34. See the [credits](#credits).

<img align="right" width="230" src="docs/images/mobile-height.png" alt="The room card on a phone, with room tools and height controls open">

* **Several sync boxes.** Each box has its own name, lights, room and saved layouts.
* **Saved layouts.** Keep as many as you like, tag them, and open one without changing the lights.
* **Try before you apply.** Test a layout on your lights for 30 seconds. The previous one comes back by itself.
* **A new room editor.** Guided setup, a height view, irregular walls, TV size and height, and phone controls.
* **Choose what each light follows.** Pick screen zones and combine them by average, dominant,
  brightest or most vibrant colour. Set a brightness per light or controller.
* **Better strip tools.** Draw bends, loops and rings, check side lengths and highlight a range on the strip.
* **Safer saving.** Every save is checked, and the last five live layouts you didn't save are kept.
* **Fixes for every setup.** Colour lights dim fully, Hue stops cleanly and WLED controllers keep their names.

The [changelog](CHANGELOG.md) has the full list.

<br clear="right">

| Choose the part of the picture each light follows | Balance every light in the room |
| --- | --- |
| [![Edge zones numbered in the order a TV strip follows them](docs/images/screen-mapping.png)](docs/images/screen-mapping.png) | [![Brightness balance with a level for each light](docs/images/brightness-balance.png)](docs/images/brightness-balance.png) |
| **Shape a strip around the TV** | **Use it on a tablet** |
| [![A strip drawn as a frame with four sides](docs/images/strip-frame.png)](docs/images/strip-frame.png) | [![The room card on a tablet](docs/images/tablet.png)](docs/images/tablet.png) |

*All pictures show the real card with invented rooms and lights.*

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

> **Upgrading from 0.6.3 or an earlier beta?** Make a Home Assistant backup first and check that it finished.
> Your first save moves the box's room and layouts into a new file. The old files stay as they were, so
> [going back](docs/troubleshooting.md#going-back-to-an-earlier-version) shows your room from that moment.
> Changes you make in the older version aren't picked up when you upgrade again.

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

If Home Assistant can't confirm a save, the card says so, looks up what was stored and keeps your drawing on screen.

> **Using Hue?** Start in the room card, where opening a layout leaves the lights alone. The device’s
> **Hue area or layout** selector applies immediately. Switching to another plain area clears live
> placements. Unsaved plans are kept as **Previous live layout**.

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

## Credits

| Who | What |
|---|---|
| [@jkomaha](https://github.com/jkomaha) | Created this project: reading the box's broadcast, the WLED, Hue, Twinkly and colour light outputs, and the first room card |
| [@chelecuche](https://github.com/chelecuche) | Fixed long WLED strips |
| [@Big-Xan](https://github.com/Big-Xan) | The 0.6.4 rework: the new room editor, saved layouts and trials, several boxes, screen zones and brightness balance, strip tools, safer saving, and the illustrated guides |

### A note from @Big-Xan

One of my favourite parts of this project is seeing a colour from the corner of the picture
reach a light across the room. I wanted to make it easier to experiment with that moment,
keep the settings that already work and try a new idea from a phone.

This contribution is a small love letter to the project. Thank you to
[@jkomaha](https://github.com/jkomaha) for making local sync possible and to everyone
who has shared a setup, tracked down a bug or helped another person get their lights working.

## Licence

Everything here, including the room card, is open source under the [MIT licence](LICENSE). You can use, change and
share it. Copies must keep the copyright and licence notice.
