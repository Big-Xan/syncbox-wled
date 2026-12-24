# Room layout card

Use a saved layout to experiment with colours and placement without losing the setup you already like.
The screenshots below use simulated lights.

[First layout](#your-first-layout) · [Hue](#optional-hue-reference) · [Phone controls](#on-a-phone) · [Mapping](#screen-mapping) · [Strip shapes](#strip-shapes) · [Sync settings](#advanced-sync-settings)

## Add the card

In dashboard edit mode choose **Add card**, search for **Sync Box room layout** and select the box by name and address.
New cards store the entry ID. Existing cards without one follow the first loaded entry until you choose a box.
Save any room edits before switching boxes. The integration registers a versioned dashboard resource automatically
in storage mode and uses the frontend loader when resource storage is unavailable.

For a manual dashboard, the card type is the only required field.
```yaml
type: custom:syncbox-room-card
title: Living room      # optional
# entry_id: YOUR_ENTRY_ID   # optional, to pin the card to one box
```

The integration serves the card. It works best full width in a sections dashboard.

## Your first layout

Start with a lamp or strip that already syncs. To follow along without changing the lights,
leave **Identify on tap** off and use the still rainbow.

1. **Save a starting point.** Open **Live layout** from the list. Select **Save this layout** and give
   it an unused name such as *Original setup*. Keep that copy for later.
2. **Place a light.** Open **Guided setup** under **Room tools** on a phone or directly above the plan
   on a larger screen. Choose an output under **Add lights → Already connected**. Drag it in
   **Placement**, then switch to **Height** to lift it. If it is already on the plan, select it there.
3. **Choose its colours.** Select **Next · Screen zones**. In **Screen mapping**, switch from **Configured** to **Screen zones**.
   For a lamp beside the sofa, tap two adjacent cells on that side and choose **Average**.
   For a TV strip, tap the cells in LED order or choose **Perimeter**. On phones, open **Edges** first.
4. **Balance the room.** Select **Next · Balance**. In **Brightness balance**, try lowering the nearest lamp to 60%.
   Finish the guide, then choose **Save this layout** and change the name to *Movie night*.
5. **Check your work.** Open *Original setup* from the list, then *Movie night*. The selected zones and level
   should change on the card. To see the result on the lights during playback, use **Try on lights**.
   Let it time out to restore the live plan, or choose **Keep changes**.

![Height view with a lamp selected and two screen zones checked](images/room-card.png)

## Layouts

Each box has its own layout list. The room switcher appears when two or more boxes are loaded.
The card remembers which sections you collapse while it stays open.

| Control | What changes | Effect on lights |
| --- | --- | --- |
| **Choosing a layout** | Opens that live plan, custom layout, backup or Hue reference in the editor. | None |
| **Save this layout** | Stores a named copy of the draft, including placements, checked mappings, levels and any Hue reference. | None |
| **Delete** | Removes one custom preset and its tags after confirmation. The drawing stays open. | None |
| **Try on lights** | Tests the visible drawing, even without edits. Keep the current Hue area. | Temporary, up to 30 seconds |
| **Restore now** | Ends a trial early. The timer also works if you close the dashboard. | Returns to the previous plan |
| **Apply to lights** or **Keep changes** | Makes the draft the active room. The first permanent apply preserves **Before first edit**. Later ones keep unsaved plans as **Previous live layout**. | Lasts until changed |

**Which drawing will I save?** Always the one you can see. If opening another layout asks to discard
your edits, cancel and save the drawing first.

**Two dashboards open?** If the live layout changed somewhere else, **Apply to lights** asks before
replacing it. If it changes again while you decide, nothing is sent. An outdated card cannot overwrite or
delete a preset. Open the preset again to continue.

**Previous live layouts.** The five most recent live plans that weren't saved as a preset stay in the list with the
time they were replaced. Open one to check it, then apply it or save it under a name.

* **Update a preset.** Choose **Save this layout**. Type an existing name or keep the prefilled one.
  Check the name, box and tags, then confirm **Overwrite preset**. A new name keeps both versions.
  Matching ignores capitalisation. The preset's tags carry over unless you edit them.
* **Delete a preset.** Open the [preset list](images/mobile-presets.png), choose **Delete** beside
  a custom preset and check the name before confirming. You can also use the bin beside the selected
  preset on desktop. Cancelling either confirmation keeps your work. The live plan,
  backups and Hue references are protected. Use a new name if the drawing uses a different Hue reference.
* **Check a wall ring.** Placement looks straight down, so a vertical ring or frame appears as a line.
  Switch to **Height** and turn on **Angled view** before redrawing it.

**Try on lights** uses incoming TV colours, even when the card shows the still rainbow.
If **Screen sync** is off, confirm a temporary test. If the box is idle, you can test a still
rainbow instead. Both options leave the switches alone. Disabled or muted outputs stay skipped.
**Keep changes** saves only the plan. The rainbow ends when the test ends.

### Optional Hue reference

Choose a **HUE REFERENCE** to start a fresh plan from Hue. With **Configured** the bridge positions and existing channel overrides drive the colours. Moving a lamp on the plan stops its position following Hue. Use **Reset position to Hue** to link it again. Choose **Room position** if the new location should also drive colour. For a fixed screen region, use **Screen zones**.

The integration reads Hue positions again when the area streams. It does not write your room back to Hue.
If an older layout has no reference, open it while the right area is active and save under a new name.

> **The device selector applies immediately.** Switching to another plain area under **Hue area or layout**
> clears the current room placements and restores configured mappings. The last five
> unsaved plans are kept as **Previous live layout**, so use **Save this layout** for anything you want to keep.
> Named layouts remain available. A full Home Assistant backup also protects device configuration,
> switches and original segment definitions.

### On a phone

Open **Room tools** for guided setup, room settings and TV setup. In **Placement**, this also includes wall drawing and reset for custom outlines. In **Height**, use **View options** for guides, snapping and the angled view. Swipe the light names to reach more lights. Edit tags or delete a custom layout in the layout list.

For a strip using **Screen zones**, **Edges** contains the four side shortcuts and **Perimeter**. **Reverse** changes the colour order. Under **Strip shape and LEDs**, use **Corners** to pick a point by number or step through the points with the arrows. **Shape & tools** contains drawing, loops, ceiling alignment, **Reverse LEDs** for physical numbering and removal.

| Height and view options | One strip corner at a time | Saving a custom layout |
| --- | --- | --- |
| ![Room tools and Height controls expanded](images/mobile-height.png) | ![A strip corner with LED number and coordinates](images/mobile-strip.png) | ![Name and tags prefilled for an existing layout](images/mobile-save.png) |

[See the same controls on a tablet](images/tablet.png)

### Advanced sync settings

Expand **Sync options → Advanced** to adjust the selected box. These are the existing Home Assistant number controls. Changes take effect immediately across all layouts on that box. Opening and saving layouts leave them alone.

* **Smoothing** ranges from 0.05 to 1 in steps of 0.05. The default is 0.6. Lower values fade more gently. At 1, colours change instantly.
* **Snap threshold** ranges from 10 to 255 in steps of 5. The default is 80. Lower values make smaller colour changes jump instantly. Raise it for smoother fades. It has no effect at smoothing 1 and is independent of the TV and height guides.

### Guided setup and brightness

**Guided setup** walks through placement, screen zones and balancing. For a ring or frame choose **Wall** to open the tilted view during setup. **Finish** closes the guide. Choose **Save this layout** or **Apply to lights** separately.

**Brightness balance** shows each placed Hue lamp or gradient strip and one level per other output. Strips on a single WLED controller share a level. Set a Hue lamp to 0% to send black, or another output to 0% to skip it. Output switches and master brightness still apply. **Identify on tap** makes a light flash briefly, whether **Screen sync** is on or off. With sync off, plain colour lights are then asked to return to the state they last reported to Home Assistant, and Twinkly to its previous mode. This can go wrong if a light doesn’t answer, or if you change it before it has reported back. WLED returns by itself when its realtime mode times out, so a strip can stay dark for a few seconds. Without sync, the Hue bridge does the flashing, so a gradient strip flashes as a whole.

![Brightness balance showing each light, its sampled colours and its level](images/brightness-balance.png)

## TV setup and light placement

1. Choose **TV setup**. Enter the diagonal size in inches for a 16:9 screen. Measure from the floor to the bottom edge of the screen in inches or centimetres, as shown.
2. Open **Height**. Drag a lamp or a strip point up or down. Use **Angled view** if lights overlap. **Guides** marks the top, middle and bottom of the TV. Tap one of those heights for exact alignment, or enable **Snap to guides** when dragging.
3. Turn on **Follow TV** in the position or strip settings for a lamp or strip attached to the TV. The whole strip moves, turns and rises with the TV. A freestanding lamp stays put.

Picking screen cells changes the colours a light uses. It leaves its position alone.

## Screen mapping

Place an existing output with **Add lights → Already connected**, by clicking or dragging it onto the plan. Select it and use the mapping menu below the grid.

| Mapping | What drives the light |
| --- | --- |
| **Configured** | The integration’s original settings, including WLED segments, Hue positions and any channel overrides. This is the default for newly placed outputs. |
| **Room position** | The light’s position relative to the TV and the optional viewing position. Existing layouts keep their spatial mapping. |
| **Screen zones** | Tap cells in travel order. Each strip starts at its lowest numbered LED or Hue segment. Use **Reverse** to flip direction. A single-colour lamp can use Average, Dominant, Brightest or Most vibrant. |
| **Advanced segments** | Custom ranges for a WLED controller or Hue strip. Check the preview before saving. |

![Sixteen edge zones numbered in the order followed by a TV strip](images/screen-mapping.png)

Hover over a cell to see its zero-based column and row. Edge shortcuts and **Perimeter** replace the current selection.
WLED blends colours between selected cells. A Hue strip uses the bridge’s addressable segments in segment-index order.
When you select more cells than segments, adjacent cells are averaged in order. Channels sharing multiple devices stay
separate. Previously placed Hue points stay in place. To group an already placed strip, remove all its individual
points from the plan and place the grouped strip. This discards their old room positions if saved.

### Keeping a baseline

With **Configured**, open **Configured LED ranges** to review the integration's saved segments. Moving corners changes the drawing only. If you change the WLED output later, copies using **Configured** follow the new ranges too.

For a copy with fixed ranges, choose **Advanced segments → Copy configured → Check & preview**. Then choose **Save this layout** and enter a new name. Only listed LEDs are fixed. Other LEDs continue to use their original settings unless another strip overrides them.

### Example for an unusual WLED run

Use **Copy configured** to start from existing custom ranges or enter a partial override.

```
0-49 left B>T
50-149 top R>L
150-199 right T>B
```

WLED ranges use absolute controller LED numbers. Later lines and later runs win when ranges overlap.
LEDs outside a partial advanced override keep their configured mapping unless another run covers them.
For a Hue strip with seven addressable segments, try `0-2 left B>T` and `3-6 top L>R` on separate lines.
Values refer to the strip's segment indices rather than entertainment channel IDs.
Use **Check & preview**, then **Apply to lights**. Switching the mapping back to **Configured** keeps the validated
alternate ranges and selected cells in the room record. No room edit changes the integration's output configuration or writes Hue area geometry.

## Strip shapes

* For a ring choose **Circle or oval**, **Flat** or **Wall**, a start side and a direction. Horizontal and vertical gradients mirror across the ring. **Around the ring** follows its circumference.
* Choose **Frame** for a square. Clear **Keep square** for a rectangle. Drag a corner to resize or enter dimensions. Select a start corner and direction. Use **Restore path** to return to the previous strip path.
* For a bent strip choose **Draw strip**. Tap the first LED, each bend, then the last LED. **Finish strip** leaves the ends apart. Tap the first point to close the shape.
* **Check LED lengths** estimates sides by distance. Adjust each side in order. The last uses the remaining LEDs. White marks the start, mint marks the side and orange marks the end. **Test on WLED** highlights the range for four seconds when adjusted or when you press **Highlight**.
* **Add another strip on …** uses the same WLED controller. Enter the first and last LED numbers for a separate strip or part of one. Overlapping overrides use the last mapped strip.

| Create a frame | Draw bends | Check LED lengths |
| --- | --- | --- |
| [![Rectangular frame with four sides](images/strip-frame.png)](images/strip-frame.png) | [![Strip following an irregular path](images/strip-drawing.png)](images/strip-drawing.png) | [![One strip section highlighted for calibration](images/strip-lengths.png)](images/strip-lengths.png) |

## The plan

* **Draw walls** starts a connected outline. Tap corners, then close the room by tapping the first corner or **Close room**. Crossing loops merge into one floor. **Reset walls** restores the default outline. Resizing the room scales positions.
* **Snap TV to walls** attracts the TV to a nearby wall. Turn it off for a rolling stand. **Flat on nearest wall** aligns the TV to the nearest edge.
* **Viewing position** adds a draggable dot. Place it in front of the TV to centre left/right sampling along the TV-to-seat line. This only affects spatial mapping.
* **Room size:** width, depth and height at the top. **m / ft** switches the units; the layout is stored in metres.
* **TV:** drag it anywhere, at any angle (across a corner, out from a wall). Select it to rotate it with the
  handle or set its position and facing in the panel. **Into nearest corner** works in rectangular rooms.
* **Lamps** are points: drag them, set their height with the slider or the Floor / Table / Shelf / Ceiling presets.
* **Strips** are paths of corners, each with the LED number at that corner. Drag a corner to move it, or drag the
  line to move the whole strip. In the panel: add or delete corners, **Closed loop** (the strip returns to its first
  corner, with the LED number where it closes), **All at ceiling** and **Reverse LEDs**.
* **Apply to lights** updates the live room immediately. Unsaved changes are marked at the top.

## Adding lights

**Add lights → Already connected** lists outputs that aren't on the plan yet, with a starting position: a WLED loop is pre-drawn as
four corners round the room, Hue lamps start at their positions from the Hue app, other lights in the middle.

**Add more lights to this room** creates a new output without leaving the card. It lists WLED controllers already in
Home Assistant and every colour light from any area, labelled with its area. A new WLED is added as one segment
covering all its LEDs; a light at 2 updates/second with restore on.

Creating a new output reloads the box and may interrupt sync briefly. Dragging an existing output only changes the
preview until you apply. New rooms leave unplaced outputs running with their original settings. Use **Pause outputs
left off the plan** to restrict a nonempty room to placed outputs. Existing nonempty layouts retain this setting
on upgrade. The selected Hue area, preset exclusions and output switches continue to apply.

## How positions map to the screen

Everything is measured from the TV, facing it:

* **Left/right** on the screen comes from how far the light is to the left or right of the TV, scaled so the
  room's widest point reaches the screen edge.
* **Up/down** comes from the light's height: near the floor follows the bottom of the screen, near the ceiling the top.
* **Ceiling** lights (top 15 % of the room height) work differently: front to back across the room runs from the top
  of the screen to the bottom, the way the ceiling looks when you lean back.

Colours are sampled smoothly between the 6 × 4 zones, so a long strip shows a gradient rather than blocks.

## Live preview

The default static rainbow sends no live colour frames to this card. Switch on **Live TV colours** in **Screen mapping** to see the box’s 6 × 4 colour samples and the light mappings during playback. Both views preview sampling before brightness scaling. A grey light may have a mapping the card cannot preview. The box supplies sampled colours only. It cannot show a video or a screenshot.

Custom TV cards can subscribe to `syncbox_wled/room/live` with an `entry_id` for the smoothed `zones` array, `cols`, `rows`,
`streaming` and selected Hue subentry `area`. The order is row by row from the top left. Dispose of the subscription
when the card disconnects. Pass `colours: false` to receive status changes without RGB frames. For slower updates, use the left, right and average screen colour sensors and their `rgb` attributes.
