# Changelog

Published versions follow the GitHub releases.

## Unreleased · 0.6.4 beta 17

Changes since 0.6.3. The [room card walkthrough](docs/room-card.md#your-first-layout)
shows how to try a new mapping while keeping the current one.

### Multiple sync boxes

* Add a named Home Assistant entry for each box. One receiver listens for broadcasts and
  routes frames by sender address. Unloading one entry leaves the others listening.
* Pick a detected IPv4 address or enter one manually. Setup checks for invalid and duplicate
  addresses and prompts you to pin the first box before adding another.
* Choose a box in the dashboard editor or switch rooms in the card. The card prompts before
  discarding unsaved edits. Each box stores its own active room, saved layouts and output levels.
* When a box goes silent and an unassigned one starts broadcasting, Home Assistant asks under
  **Settings → Repairs** whether it is the same box with a new address. Nothing changes until you confirm.

### Saved layouts and trials

* Choose a live plan, named layout, Hue reference or protected backup to open it in the editor.
  The lights stay as they are.
  **Save this layout** stores a named draft without applying it. Add up to five tags, search
  by name or tag, edit tags separately and delete unwanted custom layouts.
* Enter any existing custom name to overwrite it, preserving its tags unless edited. The preset list
  includes Delete on desktop and mobile. Both actions explain their effects and ask for confirmation.
  Recovery copies and existing Hue references stay protected.
* Two open dashboards no longer overwrite each other silently. Replacing or deleting a preset from an
  outdated card is refused, also after a restart. **Apply to lights** asks first if the live layout
  changed somewhere else. The card locks briefly while a layout loads, so a slow answer can't undo newer edits.
* Up to five previous live layouts that weren't saved are kept as **Previous live layout** with their time.
* A box's live room, presets and backups now share one file. A failed write is reported and changes
  nothing, on the lights or in storage. The files from earlier versions are read once and left as they are.
* If Home Assistant can't check whether a change was saved, or its answer gets lost, the card says so and looks up
  what is stored instead of reporting a failure. If exactly that change was saved, it is finished then.
* While Home Assistant is running, a change that has started is finished even if its request is cancelled, so the
  lights and the layout file keep matching. After a shutdown, the next start uses what was saved.
* If a trial was already over when you choose **Keep changes**, the card looks up the live layout and tells you whether
  it changed.
* A layout file that was changed outside the integration never reaches the lights by itself. Reload the box to use it.
* If the layout file goes missing or is damaged, nothing is saved over it and older layouts don't come back in its
  place. The message names the file to restore from a backup.
* **Try on lights** tests even an unchanged plan for up to 30 seconds. If Screen sync is off,
  the card asks before sending temporary TV colours. If the box is idle, it offers a still rainbow.
  Neither changes the switches or reports a simulated TV signal. The integration restores
  the previous plan even if the card closes. Use **Restore now** to stop early or **Keep changes**
  to keep the layout. A trial cannot switch Hue areas.
* **Live TV colours** explains the need for active playback. Placement explains why a vertical ring
  looks like a line when viewed from above.
* **Apply to lights** makes the draft live. The first permanent change saves **Before first edit**.
  Layouts are stored separately from output configuration.

### Room, TV and light placement

* Guided setup takes you through placement, screen zones and brightness. Switch between a
  top-down plan and straight or angled height views. Rotate the view without moving the lights.
* Draw irregular walls, undo corners or reset to a rectangle. Enter a TV diagonal and mounting
  height. Use wall snapping, height guides and optional snapping to the screen edges or centre.
* Attach lights to a moving TV, keep freestanding lights independent and add an optional viewing
  position. The screen glow follows the preview colours. The decorative cabinet has been removed.
* Select lights by name below the plan. **Identify on tap** makes a light flash briefly.
  WLED and Hue Entertainment outputs can also flash while they aren't syncing. Twinkly and other colour lights,
  including Hue lamps added as plain lights, flash only during sync.
  New rooms keep unplaced outputs on their configured mappings unless you enable pausing.

### Colour mapping and balance

* Start with a still rainbow or opt into **Live TV colours**. Choose configured colours, spatial
  mapping, ordered screen zones or advanced strip ranges. Existing spatial layouts keep their mapping.
* Select several zones for a single light and combine them by average, dominant, brightest or
  most vibrant colour. Edge and perimeter shortcuts build ordered paths for strips.
* Use **Brightness balance** to adjust Hue lamps and gradients, WLED controllers, Twinkly
  outputs and colour light groups. Master brightness and output switches still apply.
* **Sync options → Advanced** exposes the existing smoothing and snap threshold entities.
  These affect the selected box immediately across layouts. At smoothing 1 the threshold is inactive.

### WLED strips

* Look up controllers by Home Assistant device name or address. Setup shows the controller,
  LED count, a 300-LED wiring example and a diagram of the four directions.
* Inspect configured ranges read-only. Copy them into **Advanced segments** to edit and validate
  a layout-specific override. Unlisted LEDs can retain their configured mapping.
* Map multiple runs on a controller using inclusive LED ranges. Draw bends, close a loop,
  create a circle, oval or frame, and adjust dimensions, orientation, first LED and direction.
* Estimate side lengths, adjust LED counts and highlight one section on the physical strip
  for four seconds. This check is separate from a whole-room trial.

### Hue and other outputs

* Configure a Hue area’s inclusion and brightness settings for other outputs. Restore the
  selected area by ID. A saved layout can remember its Hue area and brightness overrides.
* Use bridge positions as a starting point, move a lamp locally or relink it to Hue. Refresh
  positions during streaming without writing room geometry to the bridge.
* Group compatible Hue gradient segments in device order. Check channel membership before
  applying stored overrides. Support custom ranges by segment index.
* Apply selected zones to Twinkly and Home Assistant colour lights. Use identification flashes
  to check which physical light corresponds to a point on the plan.
* The **Hue area or layout** device selector supports immediate changes from Home Assistant
  and automations. Switching to another plain area clears active placements. Choosing the current
  one changes nothing. Saved copies remain available.

### Optional TV controls

* Link a TV light or switch to each box. Enable automatic start, automatic stop and brightness
  following independently. All three switches start off.
* Use the TV light or a separate brightness source. Dimming below the starting level reduces
  the room proportionally to the percentage points lost. Raising it restores at most the preset level.
* Ignore unavailable source states and guard against linking a driven light back to its own sync controls.

### Dashboard, mobile and testing

* Narrow cards group room and view tools in collapsible menus. The strip editor shows a single
  corner with full coordinates and separates shape controls from colour direction. Wider cards
  retain the side-by-side layout.
* Register the versioned dashboard resource automatically and supply light and dark integration
  icons. Still previews receive status and position changes without live colour frames.
  Existing WebSocket subscribers keep colour updates by default.
* Add Python coverage for multiple entries, layout storage, trials, Hue references, TV links and
  strip sampling. Add Node tests for geometry, preview behaviour, replacement and per-box controls.
* Expand the setup and troubleshooting guides with an illustrated room tutorial and examples
  captured using simulated devices.

[@Big-Xan](https://github.com/Big-Xan) designed and tested the multi-room workflow, guided the room and
strip editor changes, and contributed the implementation, regression tests and illustrated guides.
This beta was checked on real WLED and Hue lights in one room, but not on a real Twinkly.

## 0.6.3 (2026-12-21)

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
