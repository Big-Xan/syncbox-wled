# Setup

## What you need

* A **Tuya-based HDMI sync box** with a "Wi-Fi sync" (or "sync to other lights") option in its app.
  Tested: FancyLEDs *HDMI 2.1 Fancy Sync Box*. Others built on the same Tuya module will probably work;
  see [Protocol](protocol.md) if yours doesn't.
* **Home Assistant 2026.x** (tested with 2026.12). The integration uses config sub-entries and needs no extra Python packages.
* At least one thing to drive: a WLED controller, a Hue bridge with an entertainment area, or any colour light in Home Assistant.

## 1. Turn on Wi-Fi sync in the box's app

Open the box in its app (FancyLEDs / Smart Life / Tuya) and enable **Wi-Fi sync**. While the box is
showing a picture it then broadcasts a 6 × 4 grid of screen colours on **UDP port 19875**, about 15 times a second.

The broadcast only reaches devices on the **same network (subnet/VLAN)** as the box. If Home Assistant is on
another VLAN, either move one of them or forward UDP 19875 broadcasts between the two.

## 2. Install and add the integration

See [Install](../README.md#install). Then **Settings → Devices & services → Add integration → Sync Box → WLED**.
There is only one entry per box.

The box's device shows:

| Entity | What it does |
|---|---|
| **Screen sync** (switch) | Master on/off for every output |
| **Brightness** | Overall brightness, 0–100 % |
| **Smoothing** | 1 = follow instantly; lower values fade between colours |
| **Snap threshold** | Colour jumps bigger than this skip the fade, so scene cuts stay sharp |
| **Streaming** (binary sensor) | On while frames are arriving |
| **Screen colour / left / right** (sensors) | Average colours, with `rgb_norm` and `brightness` attributes for your own automations |
| **Update rate** (diagnostic) | Frames per second received from the box |

## 3. Add outputs

On the integration's page use **Add WLED output**, **Add Hue entertainment area** or **Add colour lights**.
Each output is its own device with a **Sync** switch and a **Brightness**. Details: [Outputs](outputs.md).

## 4. Optional: the room card

Add `type: custom:syncbox-room-card` to a dashboard (the card is served by the integration, nothing else to install).
See [Room layout card](room-card.md).

After updating the integration, reload the dashboard with a hard refresh (Ctrl/Cmd + Shift + R) so the browser
picks up the new card.
