# Troubleshooting

Start with **Download diagnostics** on the integration's ⋮ menu: it shows whether frames arrive, the update rate,
and every output's state and last error (Hue keys are removed).

## Streaming stays off

* **Wi-Fi sync** must be on in the box's app, and the box must be showing a picture.
* Home Assistant must be on the **same subnet/VLAN** as the box. The colours are a broadcast and don't cross routers.
* Check that something on the network sees it: `sudo tcpdump -ni any udp port 19875` on any Linux host on that subnet.

## Streaming is running but no lights change

**Streaming** means the box is sending frames. Check **Screen sync** on the box device and **Sync**
on the output. Play a bright scene and watch the **Screen colour** sensors. If they stay black,
check the picture and Wi-Fi sync on the source box. Check the output level in **Brightness balance**
and any exclusions for the active Hue area.

## My placements disappeared after switching a Hue area

The device selector applies the area immediately. Open the room card, select a saved layout
and check the lights and levels, then choose **Apply to lights** to restore it.
If you have no named copy, open **Previous live layout** or **Before first edit** to check what they contain.

## Lights flicker, even with the picture paused

If several boxes are broadcasting, reserve a different IP address for each. Set **Sync box IP address** in each entry’s **Configure** menu and check that different boxes are not driving the same output.

## Sync stopped after the box got a new address

Check **Settings → Repairs** for a notice about the box and confirm its new address. If there is none, open
**Configure** on the box’s entry and pick the address it uses now. Reserve the address in your router to avoid this.

## “Could not save the change”

Home Assistant could not write the layout file. Your lights and saved layouts are unchanged, and the drawing is still
on screen. Check free disk space and the Home Assistant log, then try again.

## “Home Assistant didn’t confirm this”

The connection dropped, or the layout file could not be read back, so the change may or may not have been saved. The
card looks up what is stored and tells you whether it changed. Your drawing stays on screen. If the live layout did
change, the lights switch to it the next time a card or the device selector reads the file.

“The trial had already ended” means that your answer came after the 30 seconds, or a second time. The card compares the
live layout with the one from before the trial and tells you whether it changed.

“Your last change was not saved” means that it turned out to be lost. The layouts from before it are unchanged.

## “The layout file was changed outside this integration” or “its Hue area has changed since”

The file no longer matches what your lights use, for example after it was edited or restored while Home Assistant was
running. The lights keep their layout and nothing can be saved. Reload the box's entry under **Settings → Devices &
services** to use the file.

## “The saved layouts of this box are missing” or “damaged”

The integration stops saving instead of falling back to older layouts. If Home Assistant found invalid JSON, it kept
that file with `.corrupt` in its name.

1. Copy everything that starts with `syncbox_wled.` from `.storage` in your configuration folder to a safe place.
2. Stop Home Assistant.
3. Restore the file named in the message from a backup, then start Home Assistant.

Without a backup you can start again from the layouts you had before upgrading to 0.6.4: with Home Assistant stopped,
move both `syncbox_wled.rooms.…` and `syncbox_wled.rooms_moved.…` for that box out of `.storage`. Anything saved since the
upgrade is lost.

## Going back to an earlier version

Versions up to 0.6.4 beta 8 kept layouts in other files. This version leaves those as they were at the upgrade, so an
older version shows the layouts from that moment. Changes made there after your first save in this version are not
picked up again when you return.

## The rainbow stays still

The rainbow is the default preview. Select the right box, enable Wi-Fi sync in its app, play
video and turn on **Screen mapping → Live TV colours**. The card falls back to the rainbow
when no colours arrive.

## Try on lights

**Streaming** means Home Assistant is receiving colours. **Screen sync** controls whether it
sends them to lights. If the switch is off, **Try on lights** asks before temporarily sending
TV colours. If no colours arrive, you can confirm a still rainbow test instead. Neither changes
your switches. Check each output's Sync switch, level and placement if it stays dark.

You can try a finished plan without moving anything. Finish or cancel
an open wall or strip drawing first. A trial cannot switch Hue areas. If the card shows another
area, save the draft under a new name before opening a layout for the active area.

## The card shows "Configuration error" or an old version

After an update the browser still has the old card. Hard refresh (Ctrl/Cmd + Shift + R). On the companion app,
clear the frontend cache from the app's settings.

## A WLED stays dark

* The WLED itself must be **on**. A WLED switched off (from its app, Home Assistant, HomeKit, a scene) ignores the stream.
* If **Pause outputs left off the plan** is on, place the output on the plan or turn that option off, then choose **Apply to lights**.
* The output's Sync switch and Brightness, and the box's Screen sync, must be on.
* WLED's *Info* page shows **Live: DDP** and the sender's address while it is receiving.

## A light keeps syncing after removing it from the plan

New rooms let unplaced outputs follow their original settings. Use the output’s Sync switch to stop it. To remove an output completely, delete it on the
integration page.

## Lights lag behind the picture

Each hop adds delay: box → Home Assistant over Wi-Fi, then Home Assistant → light. Wired Home Assistant is fine;
the Wi-Fi hops are usually the problem.

* Set **Smoothing** to 1 to rule out the fade.
* Ping the box and the WLED for a minute. Averages above ~40 ms or spikes over 150 ms are visible on screen.
* Most of these devices are 2.4 GHz only. Look at the access point's 2.4 GHz **channel utilisation**: above ~60 %
  the stream queues. Spreading 2.4 GHz devices across access points on different channels (1, 6, 11) helps more
  than changing channel, when the load is your own devices.
* ESP-based devices (WLED, the box) stay on the access point they joined and don't roam. After moving access points,
  reconnect them so they pick the nearest.
* Colour lights through other integrations (Zigbee, cloud) are inherently slower; use WLED or Hue for fast scenes.

## Hue lamps don't follow

* The output's Sync switch shows `last_error`. If it points at authentication, re-add the area using the link button.
* Only one entertainment stream can run per bridge. Stop the Hue Sync app or box first.
* Check the selected entertainment area, exclusions and brightness. If **Pause outputs left off the plan** is enabled, place the intended output or turn pausing off.
