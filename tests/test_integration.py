"""End-to-end tests inside a real (in-process) Home Assistant core.

Run with pytest-homeassistant-custom-component on Python 3.13+.
"""
import asyncio
import socket
from pathlib import Path
from unittest.mock import patch

import pytest

pytest.importorskip("pytest_homeassistant_custom_component")

from homeassistant import config_entries  # noqa: E402
from homeassistant.data_entry_flow import FlowResultType  # noqa: E402
from pytest_homeassistant_custom_component.common import MockConfigEntry  # noqa: E402

from custom_components.syncbox_wled.const import DOMAIN  # noqa: E402
from pcap import udp_payloads  # noqa: E402

FIX = Path(__file__).parent / "fixtures"
LAYOUT = {"start_corner": "front_right", "direction": "toward_front",
          "side_1": 94, "side_2": 44, "side_3": 95, "side_4": 43, "offset": 0}


@pytest.fixture(autouse=True)
def auto_enable(enable_custom_integrations, socket_enabled):  # noqa: ANN001
    yield


async def test_config_flow(hass):
    with patch("custom_components.syncbox_wled.config_flow._wled_info",
               return_value={"name": "Tray", "leds": {"count": 300}}):
        r = await hass.config_entries.flow.async_init(DOMAIN, context={"source": config_entries.SOURCE_USER})
        assert r["type"] is FlowResultType.FORM and r["step_id"] == "user"
        r = await hass.config_entries.flow.async_configure(r["flow_id"], {"host": "10.9.9.9"})
        assert r["step_id"] == "layout"
        bad = await hass.config_entries.flow.async_configure(r["flow_id"], {**LAYOUT, "side_1": 400})
        assert bad["errors"] == {"base": "too_many_leds"}
        r = await hass.config_entries.flow.async_configure(r["flow_id"], LAYOUT)
    assert r["type"] is FlowResultType.CREATE_ENTRY
    assert r["title"] == "Sync Box → Tray" and r["data"]["led_count"] == 300
    await hass.config_entries.async_unload(r["result"].entry_id)


async def test_stream_to_ddp(hass):
    # Fake WLED: a UDP socket on 127.0.0.1:4048
    wled = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    wled.bind(("127.0.0.1", 4048))
    wled.setblocking(False)

    entry = MockConfigEntry(domain=DOMAIN, unique_id="127.0.0.1",
                            data={"host": "127.0.0.1", "led_count": 300, **LAYOUT})
    entry.add_to_hass(hass)
    assert await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done()

    states = {s.entity_id: s for s in hass.states.async_all()}
    assert "switch.sync_box_wled_screen_sync" in states or any(e.startswith("switch.") for e in states)

    # Replay the red-preset packets from the capture
    pkts = [p for p in udp_payloads(FIX / "solid.pcap")][-200:]
    tx = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    got = None
    for p in pkts[:40]:
        tx.sendto(p, ("127.0.0.1", 19875))
        await asyncio.sleep(0.03)
        try:
            got = wled.recv(2000)
        except BlockingIOError:
            pass
    assert got is not None, "no DDP frame sent"
    assert got[0] == 0x41 and len(got) == 10 + 900  # DDP header + 300 RGB
    engine = entry.runtime_data
    assert engine.streaming and engine.frame.cols == 6 and engine.frame.rows == 4

    # Status push updates the sensors
    await asyncio.sleep(1.2)
    await hass.async_block_till_done()
    streaming = [s for s in hass.states.async_all("binary_sensor")]
    assert streaming and streaming[0].state == "on"
    colour = [s for s in hass.states.async_all("sensor") if s.state.startswith("#")]
    assert len(colour) == 3

    # Switch off -> no more frames
    sw = hass.states.async_all("switch")[0].entity_id
    await hass.services.async_call("switch", "turn_off", {"entity_id": sw}, blocking=True)
    while True:
        try:
            wled.recv(2000)
        except BlockingIOError:
            break
    tx.sendto(pkts[0], ("127.0.0.1", 19875))
    await asyncio.sleep(0.2)
    with pytest.raises(BlockingIOError):
        wled.recv(2000)

    assert await hass.config_entries.async_unload(entry.entry_id)
    await hass.async_block_till_done()
    tx.close()
    wled.close()


async def test_options_hue_pairing(hass):
    entry = MockConfigEntry(domain=DOMAIN, unique_id="127.0.0.1",
                            data={"host": "127.0.0.1", "led_count": 300, **LAYOUT})
    entry.add_to_hass(hass)
    await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done()
    assert hass.states.get("switch.mock_title_hue_sync") is None  # no Hue until configured

    r = await hass.config_entries.options.async_init(entry.entry_id)
    assert r["type"] is FlowResultType.MENU and "hue" in r["menu_options"]
    r = await hass.config_entries.options.async_configure(r["flow_id"], {"next_step_id": "hue"})
    with patch("custom_components.syncbox_wled.config_flow._hue_pair",
               return_value=(None, "hue_link_button")):
        bad = await hass.config_entries.options.async_configure(r["flow_id"], {"hue_host": "10.9.9.10"})
    assert bad["errors"] == {"base": "hue_link_button"}
    with patch("custom_components.syncbox_wled.config_flow._hue_pair",
               return_value=({"hue_app_key": "k", "hue_client_key": "00" * 16}, None)), \
         patch("custom_components.syncbox_wled.config_flow._hue_areas", return_value={"cfg1": "TV"}):
        r = await hass.config_entries.options.async_configure(r["flow_id"], {"hue_host": "10.9.9.10"})
        assert r["step_id"] == "hue_area"
        r = await hass.config_entries.options.async_configure(r["flow_id"], {"hue_entertainment_config": "cfg1"})
    assert r["type"] is FlowResultType.CREATE_ENTRY
    await hass.async_block_till_done()
    assert entry.options["hue_entertainment_config"] == "cfg1"
    assert hass.states.get("switch.mock_title_hue_sync") is not None  # reloaded with Hue
    await hass.config_entries.async_unload(entry.entry_id)
