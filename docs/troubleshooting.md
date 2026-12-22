# Troubleshooting

Start with **Download diagnostics** on the integration's ⋮ menu: it shows whether frames arrive, the update rate,
and every output's state and last error (Hue keys are removed).

## Streaming stays off

* **Wi-Fi sync** must be on in the box's app, and the box must be showing a picture.
* Home Assistant must be on the **same subnet/VLAN** as the box. The colours are a broadcast and don't cross routers.
* Check that something on the network sees it: `sudo tcpdump -ni any udp port 19875` on any Linux host on that subnet.

## Lights flicker, even with the picture paused

More than one sync box may be broadcasting on the network. From 0.6.3 the integration follows only one: the first it
hears, switching only after that box has been silent for a minute. The log warns when it hears another.

To choose the box yourself, open the integration's **Configure** and set **Sync box IP address**. Give that box a fixed
address (DHCP reservation) in your router. The diagnostics download lists every box heard, under `boxes`.

On older versions, turn off Wi-Fi sync on the other box or unplug it.

## The card shows "Configuration error" or an old version

After an update the browser still has the old card. Hard refresh (Ctrl/Cmd + Shift + R). On the companion app,
clear the frontend cache from the app's settings.

## A WLED stays dark

* The WLED itself must be **on**. A WLED switched off (from its app, Home Assistant, HomeKit, a scene) ignores the stream.
* With a saved room layout, only lights **placed on the plan** run.
* The output's Sync switch and Brightness, and the box's Screen sync, must be on.
* WLED's *Info* page shows **Live: DDP** and the sender's address while it is receiving.

## A light keeps syncing after removing it from the plan

From 0.5.2 unplaced outputs are idle once a layout exists. To remove an output completely, delete it on the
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
* Lamps must be in the selected entertainment area, and placed on the room plan if a layout is saved.
