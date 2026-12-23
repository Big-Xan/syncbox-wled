# Setup

## What you need

* A **Tuya-based HDMI sync box** with a "Wi-Fi sync" (or "sync to other lights") option in its app.
  Tested: FancyLEDs *HDMI 2.1 Fancy Sync Box*. Others built on the same Tuya module will probably work;
  see [Protocol](protocol.md) if yours doesn't.
* **Home Assistant 2026.x** (tested with 2026.12). The integration uses config sub-entries and needs no extra Python packages.
* At least one WLED controller, Hue bridge with an entertainment area, Twinkly string or colour light in Home Assistant.

## 1. Turn on Wi-Fi sync in the box's app

Open the box in its app (FancyLEDs / Smart Life / Tuya) and enable **Wi-Fi sync**. While the box is
showing a picture it then broadcasts a 6 × 4 grid of screen colours on **UDP port 19875**, about 15 times a second.

The broadcast only reaches devices on the **same network (subnet/VLAN)** as the box. If Home Assistant is on
another VLAN, either move one of them or forward UDP 19875 broadcasts between the two.

## 2. Install and add the integration

See [Install](../README.md#install). Then **Settings → Devices & services → Add integration → Sync Box → WLED**.
Give each box a name, such as **Den** or **Loft**. For one box you can leave the address blank.
With more than one box on the network, reserve a different IPv4 address for each box in your router.
If an address changes anyway, Home Assistant shows a notice under **Settings → Repairs** once the box has been
silent for a minute and an unassigned one is broadcasting. Confirm the new address there. The broadcast doesn't say
which box it comes from, so the integration never switches by itself.
Open **Configure** on the first entry and select or enter its address before using **Add device** for the second.
Each entry accepts frames only from its assigned IP. Use separate outputs for each box to avoid competing streams.

The box's device shows:

| Entity | What it does |
|---|---|
| **Hue area or layout** | [Applies immediately](outputs.md#switching-layouts-from-home-assistant). Switching to another plain area clears live placements. |
| **Start with TV lights** | Start screen sync when the linked TV light or switch turns on |
| **Stop with TV lights** | Stop screen sync when that source turns off |
| **Follow brightness** | Dim all outputs relative to the level at sync start |
| **Screen sync** (switch) | Master on/off for every output |
| **Brightness** | Overall brightness, 0–100 % |
| **Smoothing** | At 1, colours change instantly. Lower values fade between colours. |
| **Snap threshold** | Colour jumps bigger than this skip the fade, so scene cuts stay sharp |
| **Streaming** (binary sensor) | On while frames are arriving |
| **Screen colour / left / right** (sensors) | Average colours, with `rgb_norm` and `brightness` attributes for your own automations |
| **Update rate** (diagnostic) | Frames per second received from the box |

## 3. Add outputs

On the integration's page use **Add WLED output**, **Add Hue entertainment area**, **Add Twinkly lights**
or **Add colour lights**. Each [output](outputs.md) is a device with its own **Sync** switch and **Brightness**.

## 4. Optional: the room card

Add `type: custom:syncbox-room-card` to a dashboard (the card is served by the integration, nothing else to install).
See [Room layout card](room-card.md).

After updating the integration, reload the dashboard with a hard refresh (Ctrl/Cmd + Shift + R) so the browser
picks up the new card.

## Optional TV controls for each box

Open **Configure** on the box and choose its own TV light or sync switch. A separate brightness source can be a light or a number from 0 to 100. Leave it blank to use the selected light. Use a separate source for each room. Enable only the device switches you want. All three start off.

For manual start, leave **Start with TV lights** off. Enable **Follow brightness**, set the TV light to 75% and turn on **Screen sync**. Dropping to 65% gives each output 90% of its preset strength. A lamp at 60% becomes 54%. Raising the TV light to 80% returns the lamp to 60%. The next start sets a fresh reference.
