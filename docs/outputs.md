# Outputs

Each integration entry represents one sync box. Add its **outputs** on the integration page or use
**Add lights → Add more lights to this room** on the card. Each output has a **Sync** switch and
a **Brightness** control. The box's Screen sync, Brightness, Smoothing and Snap threshold apply to all its outputs.

The [room card](room-card.md) lets you save alternate mappings per light or strip without replacing its settings.
New rooms keep unplaced outputs running by default. The room can optionally pause them.

## The screen grid

The box reports a **6 × 4 grid**: columns 0–5 left to right, rows 0–3 top to bottom.
Settings below refer to it with:

* **Regions** (one averaged colour): `all left right top bottom center top_left top_right bottom_left bottom_right`,
  or a block such as `c0-1 r0-3` (columns 0–1, rows 0–3).
* **Paths** (colours run along the LEDs, WLED only): `top R>L`, `left T>B`, `bottom L>R`, `right B>T`,
  `row1 L>R`, `col3 T>B`.

## WLED

Select the controller by its Home Assistant device name and address, or enter a host or IP manually. The LED count is read from the controller when the output is added;
after changing it in WLED, open the output's **⋮ → Reconfigure** and submit to read it again.
Frames go out over **DDP (UDP 4048) at 40 fps**. When the box stops, the integration stops sending and WLED returns
to its own effect after a few seconds.

**Room loop:** a strip that runs around the room. Pick the corner where LED 0 is, which way the strip runs first,
the number of LEDs on each wall and any dark LEDs at the start. The TV wall shows the top of the screen, the side walls
the screen's sides, and the back wall the bottom.

**Segments:** one line per run of LEDs, `<first>-<last> <region or path>`:

```
0-49 left B>T
50-149 top L>R
150-199 right T>B
200-299 bottom R>L
```

![Clockwise TV layout with 300 LEDs](../custom_components/syncbox_wled/frontend/segments.svg)

From the front, LED 0 is at bottom left. Both endpoints count. The example uses 50, 100, 50 and 100 LEDs.
Scale the ranges to your own strip. A new 300-LED segment layout starts with these four lines.

Turn WLED on (in WLED or Home Assistant): a WLED that is switched off ignores the stream.

## Philips Hue entertainment area

Streams over the Hue **Entertainment API** at about 25 updates a second.

1. In the Hue app, create an **entertainment area** with the lamps and place them. Their left/right and
   high/low positions decide which part of the screen each follows.
2. **Add Hue entertainment area**, enter the bridge IP and either press the bridge's link button, or paste an
   existing application key and client key.
3. Pick the area. Optionally override lamps, one per line: `channel=region`, e.g. `0=left`.

While streaming, the bridge locks those lamps to the stream; they return to normal a few seconds after it stops.
The output's Sync switch has `streaming` and `last_error` attributes.

### Area presets

Add your WLED, colour light and Twinkly outputs first. Add each entertainment area separately.
Choose **Set up a preset for other lights and strips** when adding or reconfiguring an area.
For each output choose whether to include it and set its brightness as a percentage of its normal level.
For example, a strip set to 80% with a 50% movie preset runs at 40% when master brightness is 100%.
A group of lights shares one setting. Add each bulb separately for individual control.

Only the selected Hue area streams. The integration remembers the area by its ID. If you remove it,
the first available area becomes active. The Sync switch attribute `preset_percent` shows the active
multiplier, with 0 for an excluded output. New outputs default to 100% until configured.
To change a preset, reconfigure its Hue area. Leaving the preset checkbox unchecked preserves existing settings.

### Switching layouts from Home Assistant

The device’s **Hue area or layout** control and the `select.select_option` action apply a choice immediately.
Open a layout in the room card to inspect it first.

| Selection | Effect on the active room |
| --- | --- |
| A name ending in **· CUSTOM** | Loads the saved positions, levels, mappings and any linked Hue area. |
| Another plain Hue area | Clears live placements and returns to the configured mappings for that area. |
| **Configured outputs** on a box without Hue | Clears live placements and returns to the original output settings. |
| The plain area or **Configured outputs** when already shown | Nothing. Placements stay, even unnamed ones. |
| A **· CUSTOM** layout when already shown | Loads the saved copy again. |

Named copies remain in the library. Unsaved plans are kept as **Previous live layout** in the room card.
To clear placements while the plain area is already shown, open its Hue reference in the card and apply it, or remove
the lights from the plan. An automation cannot do this by selecting the same area again.

## Twinkly

Trees, curtains and strings from Twinkly (local API, firmware 2.x). The integration switches the Twinkly into
**real-time mode** while the screen streams, sends every LED's colour about 25 times a second over UDP 7777, and
puts its previous mode (effect, movie, colour) back a few seconds after the screen stops. While syncing it ignores
the Twinkly app and Home Assistant's own Twinkly controls.

**Map it first** in the Twinkly app (the camera scan). The integration reads the 3D position of every LED from
the Twinkly; without a mapping the LEDs are treated as one vertical line.

| Setting | Default | |
|---|---|---|
| Mapping | Screen edge | **Screen edge on its side, top to bottom**: a Twinkly left of the TV shows the screen's left edge, its top following the top of the screen and its base the bottom (right of the TV: the right edge). **One light at its place in the room**: the whole Twinkly shows one colour, the part of the screen in its direction, like a lamp there. **Whole picture**: the Twinkly becomes a small copy of the screen, left/right across it and top/bottom up it. **Each LED follows its own place**: like the other lights, per LED (subtle for a tree). |
| Mirror left and right | off | Use if the mapping was scanned from behind |
| Height | 2.3 m | Used for room mapping |

## Colour lights

Any light with colour (RGB, XY or HS) in Home Assistant, from any area. They are updated through their own
integration, so keep the rate modest:

| Setting | Default | |
|---|---|---|
| Screen region | `all` | Which part of the screen to follow |
| Updates per second | 2 | Higher rates can flood Zigbee and cloud lights |
| Fade time | 0.5 s | Transition per update |
| Restore when sync stops | on | Tries to return the lights to the state Home Assistant recorded when sync started |
