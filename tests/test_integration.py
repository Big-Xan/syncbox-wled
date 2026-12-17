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
from homeassistant.helpers import entity_registry as er  # noqa: E402
from pytest_homeassistant_custom_component.common import MockConfigEntry, async_mock_service  # noqa: E402

from custom_components.syncbox_wled.const import DOMAIN  # noqa: E402
from pcap import udp_payloads  # noqa: E402

FIX = Path(__file__).parent / "fixtures"
LAYOUT = {"start_corner": "front_right", "direction": "toward_front",
          "side_1": 94, "side_2": 44, "side_3": 95, "side_4": 43, "offset": 0}


@pytest.fixture(autouse=True)
def auto_enable(enable_custom_integrations, socket_enabled):  # noqa: ANN001
    yield


def _uid_entity(hass, domain, uid):
    return er.async_get(hass).async_get_entity_id(domain, DOMAIN, uid)


async def test_config_flow_and_wled_output(hass):
    r = await hass.config_entries.flow.async_init(DOMAIN, context={"source": config_entries.SOURCE_USER})
    r = await hass.config_entries.flow.async_configure(r["flow_id"], {})
    assert r["type"] is FlowResultType.CREATE_ENTRY and r["title"] == "Sync Box"
    entry = r["result"]
    await hass.async_block_till_done()

    with patch("custom_components.syncbox_wled.config_flow._wled_info",
               return_value={"name": "Tray", "leds": {"count": 300}}):
        r = await hass.config_entries.subentries.async_init((entry.entry_id, "wled"), context={"source": "user"})
        r = await hass.config_entries.subentries.async_configure(r["flow_id"], {"host": "10.9.9.9", "mode": "loop"})
        assert r["step_id"] == "loop"
        bad = await hass.config_entries.subentries.async_configure(r["flow_id"], {**LAYOUT, "side_1": 400})
        assert bad["errors"] == {"base": "too_many_leds"}
        r = await hass.config_entries.subentries.async_configure(r["flow_id"], LAYOUT)
        assert r["type"] is FlowResultType.CREATE_ENTRY

        r = await hass.config_entries.subentries.async_init((entry.entry_id, "wled"), context={"source": "user"})
        r = await hass.config_entries.subentries.async_configure(r["flow_id"], {"host": "10.9.9.8", "mode": "segments"})
        bad = await hass.config_entries.subentries.async_configure(r["flow_id"], {"segments": "0-500 top L>R"})
        assert bad["errors"] == {"base": "bad_segments"}
        r = await hass.config_entries.subentries.async_configure(r["flow_id"], {"segments": "0-29 right B>T\n30-89 top R>L"})
        assert r["type"] is FlowResultType.CREATE_ENTRY
    await hass.async_block_till_done()
    assert len(entry.subentries) == 2
    assert len(entry.runtime_data.outputs) == 2
    for sid in entry.subentries:
        assert _uid_entity(hass, "switch", f"{entry.entry_id}_{sid}_enabled")
    await hass.config_entries.async_unload(entry.entry_id)


async def test_migrate_v1_with_hue(hass):
    entry = MockConfigEntry(domain=DOMAIN, version=1, unique_id="10.9.9.9",
                            data={"host": "10.9.9.9", "led_count": 300, **LAYOUT},
                            options={"hue_host": "10.9.9.10", "hue_app_key": "k", "hue_client_key": "00" * 16,
                                     "hue_entertainment_config": "cfg1"})
    entry.add_to_hass(hass)
    old = er.async_get(hass).async_get_or_create("switch", DOMAIN, f"{entry.entry_id}_hue_sync", config_entry=entry,
                                                  suggested_object_id="living_room_hue_sync")
    keep = er.async_get(hass).async_get_or_create("switch", DOMAIN, f"{entry.entry_id}_sync", config_entry=entry,
                                                   suggested_object_id="living_room_screen_sync")
    assert await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done()
    assert entry.version == 2 and entry.data == {} and entry.unique_id == DOMAIN
    types = sorted(s.subentry_type for s in entry.subentries.values())
    assert types == ["hue", "wled"]
    wled = next(s for s in entry.subentries.values() if s.subentry_type == "wled")
    assert wled.data["side_1"] == 94 and wled.data["mode"] == "loop"
    hue = next(s for s in entry.subentries.values() if s.subentry_type == "hue")
    # entity ids survive: the old Hue switch is now the Hue output's switch, master switch unchanged
    assert _uid_entity(hass, "switch", f"{entry.entry_id}_{hue.subentry_id}_enabled") == old.entity_id
    assert _uid_entity(hass, "switch", f"{entry.entry_id}_sync") == keep.entity_id
    assert hass.states.get(old.entity_id) is not None
    await hass.config_entries.async_unload(entry.entry_id)


async def test_stream_segments_and_lights(hass):
    # Fake WLED: a UDP socket on 127.0.0.1:4048
    wled = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    wled.bind(("127.0.0.1", 4048))
    wled.setblocking(False)
    turn_on = async_mock_service(hass, "light", "turn_on")
    snap = async_mock_service(hass, "scene", "create")
    restore = async_mock_service(hass, "scene", "turn_on")

    entry = MockConfigEntry(domain=DOMAIN, version=2, unique_id=DOMAIN, data={}, subentries_data=[
        {"data": {"host": "127.0.0.1", "led_count": 120, "mode": "segments",
                  "segments": "0-29 right B>T\n30-89 top R>L\n90-119 center"},
         "subentry_type": "wled", "title": "Strip", "unique_id": None},
        {"data": {"entity_id": ["light.lamp"], "region": "left", "rate": 5, "transition": 0, "restore": True},
         "subentry_type": "light", "title": "Lamp", "unique_id": None},
    ])
    entry.add_to_hass(hass)
    assert await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done()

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
    await hass.async_block_till_done()
    assert got is not None and got[0] == 0x41 and len(got) == 10 + 360
    # solid preset: every lit LED carries the same dominant colour
    px = got[10:]
    assert px[0:3] == px[357:360] and max(px[0:3]) > 0
    assert snap and snap[0].data["snapshot_entities"] == ["light.lamp"]
    assert turn_on and turn_on[-1].data["entity_id"] == ["light.lamp"]
    assert len(turn_on) <= 4  # rate-limited and de-duplicated, not 40 calls

    await asyncio.sleep(1.2)
    await hass.async_block_till_done()
    assert hass.states.async_all("binary_sensor")[0].state == "on"
    assert len([s for s in hass.states.async_all("sensor") if s.state.startswith("#")]) == 3

    # Master switch off -> WLED stops, lamp restored
    master = _uid_entity(hass, "switch", f"{entry.entry_id}_sync")
    await hass.services.async_call("switch", "turn_off", {"entity_id": master}, blocking=True)
    await hass.async_block_till_done()
    assert restore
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
