# Changelog

All notable changes. Versions follow the GitHub releases.

## 0.6.3 (unreleased)

* Fixed lights flickering when two sync boxes are on the same network (#2). The integration now follows one box and
  ignores the others. **Configure** has a new option to choose the box by IP address.
* Fixed WLED strips longer than 480 LEDs staying dark: frames are now split into several DDP packets (#1, thanks
  @chelecuche).
* Fixed Twinkly lights taking 15 seconds to rejoin when another app had logged in to them.
* Diagnostics list every box heard, with its frame rate.

## 0.6.2 (2026-12-19)

* Twinkly: new default mapping, **screen edge on its side, top to bottom**. A tree beside the TV shows that side of
  the screen in sections from top to bottom.

## 0.6.1 (2026-12-19)

* Twinkly: new default mapping, **one light at its place in the room** (the whole tree follows the screen in its
  direction, like a lamp there). Whole-picture and per-LED mappings stay as options.
* Twinkly: recovers within seconds when another client (such as Home Assistant's Twinkly integration) takes its
  login session.

## 0.6.0 (2026-12-19)

* **Twinkly output**: real-time streaming to Twinkly trees and strings at ~25 fps, using the Twinkly's own 3D LED
  mapping. Shows the whole picture on the tree, or follows its place in the room. Previous mode restored afterwards.
* Room card: Twinkly devices in the "Add a light to the sync" picker.

## 0.5.4 (2026-12-17)

* Passes Home Assistant's hassfest check: manifest key order, no angle brackets in UI text.

## 0.5.3 (2026-12-17)

* Diagnostics download (Hue keys removed).
* Documentation in `docs/`, CI (hassfest, HACS check, tests) and a `syncbox_wled.zip` attached to each release.

## 0.5.2 (2026-12-16)

* Lights removed from (or never placed on) the room plan stay idle once a layout exists.

## 0.5.1 (2026-12-16)

* Light picker lists every colour light in Home Assistant, from any area. Removed the 'area outside the room' option.

## 0.5.0 (2026-12-16)

* Room card: add WLED controllers and colour bulbs straight from the card, and place lights outside the room.

## 0.4.6 (2026-12-16)

* Room card: drag a whole strip or loop by its line.

## 0.4.5 (2026-12-16)

* TV can be placed anywhere in the room at any angle, e.g. across a corner or out from a wall.

## 0.4.4 (2026-12-16)

* The TV can sit on any wall of the room; lights map as seen facing it.

## 0.4.3 (2026-12-16)

* Room card no longer overlaps the cards below it in sections dashboards.

## 0.4.2 (2026-12-16)

* Room card: closed 4-corner loops; TV can be moved and resized, and left/right now follows the TV position.

## 0.4.1 (2026-12-16)

* Room card: metric/imperial toggle.

## 0.4.0 (2026-12-16)

* Room layout card: place lights in a top-down room plan and each follows the part of the screen in its direction. Add with `type: custom:syncbox-room-card`.

## 0.3.0 (2026-12-16)

* Configurable layouts: outputs (WLED / Hue / any colour light) added as sub-entries, screen regions and custom WLED segments, per-output switch and brightness. Existing 0.2 setups migrate automatically.

## 0.2.1 (2026-12-15)

* Hue setup can use an existing application key + clientkey instead of pressing the link button.

## 0.2.0 (2026-12-15)

* Adds optional Philips Hue Entertainment streaming (~25 Hz) for lamps in a Hue entertainment area. Configure via the integration's options.

## 0.1.0 (2026-12-15)

* Core integration: decoder for the Tuya HDMI sync box Wi-Fi sync broadcast, rectangle-loop layout, 40 fps DDP to WLED, config + options flow, sync/brightness/smoothing/snap controls, screen colour sensors. Experimental.
