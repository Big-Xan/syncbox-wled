# Outputs

The integration entry is the sync box. Everything it drives is an **output**: a sub-entry added from the
integration page, or from the room card's **Add a light to the sync**. Each output has a **Sync** switch and a
**Brightness**; the box's Screen sync, Brightness, Smoothing and Snap apply on top.

When a [room layout](room-card.md) is saved, each placed output follows the room instead of the settings
below, and outputs that aren't placed stay idle.

## The screen grid

The box reports a **6 × 4 grid**: columns 0–5 left to right, rows 0–3 top to bottom.
Settings below refer to it with:

* **Regions** (one averaged colour): `all left right top bottom center top_left top_right bottom_left bottom_right`,
  or a block such as `c0-1 r0-3` (columns 0–1, rows 0–3).
* **Paths** (colours run along the LEDs, WLED only): `top R>L`, `left T>B`, `bottom L>R`, `right B>T`,
  `row1 L>R`, `col3 T>B`.

## WLED

Enter the controller's host or IP. The LED count is read from the controller when the output is added;
after changing it in WLED, open the output's **⋮ → Reconfigure** and submit to read it again.
Frames go out over **DDP (UDP 4048) at 40 fps**. When the box stops, the integration stops sending and WLED returns
to its own effect after a few seconds.

**Room loop:** a strip that runs around the room. Pick the corner where LED 0 is, which way the strip runs first,
the number of LEDs on each wall and any dark LEDs at the start. The TV wall shows the top of the screen, the side walls
the screen's sides, and the back wall the bottom.

**Segments:** one line per run of LEDs, `<first>-<last> <region or path>`:

```
0-29    right B>T     # up the right of the TV
30-89   top R>L       # across the top
90-119  left T>B      # down the left
120-149 center        # one solid colour, e.g. a shelf strip
```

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
| Restore when sync stops | on | Puts the lights back as they were |
