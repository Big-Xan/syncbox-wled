# Room layout card

![Room layout card](images/room-card.png)

Instead of describing outputs in screen terms, draw the room and put the lights where they really are.
Each light then follows the part of the screen in its direction, as seen from the sofa.

```yaml
type: custom:syncbox-room-card
title: Living room      # optional
entry_id: 01ABC...      # optional; only needed with more than one sync box
```

The card is served by the integration; there is nothing else to install. It works best full width in a
sections dashboard.

## The plan

* **Room size:** width, depth and height at the top. **m / ft** switches the units; the layout is stored in metres.
* **TV:** drag it anywhere, at any angle (across a corner, out from a wall). Select it to rotate it with the
  handle or set position, facing and width in the panel. **Into nearest corner** angles it across the closest corner.
* **Lamps** are points: drag them, set their height with the slider or the Floor / Table / Shelf / Ceiling presets.
* **Strips** are paths of corners, each with the LED number at that corner. Drag a corner to move it, or drag the
  line to move the whole strip. In the panel: add or delete corners, **Closed loop** (the strip returns to its first
  corner, with the LED number where it closes), **All at ceiling** and **Reverse LEDs**.
* **Save** applies the layout immediately. Unsaved changes are marked at the top.

## Adding lights

**Add to room** lists outputs that aren't on the plan yet, with a starting position: a WLED loop is pre-drawn as
four corners round the room, Hue lamps start at their positions from the Hue app, other lights in the middle.

**Add a light to the sync** creates a new output without leaving the card. It lists WLED controllers already in
Home Assistant and every colour light from any area, labelled with its area. A new WLED is added as one segment
covering all its LEDs; a light at 2 updates/second with restore on.

Once a layout with at least one light is saved, **only placed outputs run**. Remove a light from the plan to pause
it; its Sync switch shows `placed_in_room: false`.

## How positions map to the screen

Everything is measured from the TV, facing it:

* **Left/right** on the screen comes from how far the light is to the left or right of the TV, scaled so the
  room's widest point reaches the screen edge.
* **Up/down** comes from the light's height: near the floor follows the bottom of the screen, near the ceiling the top.
* **Ceiling** lights (top 15 % of the room height) work differently: front to back across the room runs from the top
  of the screen to the bottom, the way the ceiling looks when you lean back.

Colours are sampled smoothly between the 6 × 4 zones, so a long strip shows a gradient rather than blocks.

## Live preview

While the box streams, the plan and the mini screen show live colours. **Test pattern** fills the screen with a
fixed rainbow so you can check the mapping without a film. Selecting a light marks where it samples on the mini screen.
