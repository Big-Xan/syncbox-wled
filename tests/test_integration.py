"""End-to-end tests inside a real (in-process) Home Assistant core.

Run with pytest-homeassistant-custom-component on Python 3.13+.
"""
import asyncio
import socket
from pathlib import Path
from types import SimpleNamespace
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


@pytest.fixture(autouse=True)
def receive_on_this_computer_only(monkeypatch, socket_enabled):  # noqa: ANN001
    """Never listen on the network: a real sync box nearby would feed its frames into the tests."""
    from custom_components.syncbox_wled import engine

    class LoopbackSocket(socket.socket):
        def bind(self, address):
            super().bind(("127.0.0.1", address[1]))

    monkeypatch.setattr(engine, "socket", SimpleNamespace(**{**vars(socket), "socket": LoopbackSocket}))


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


async def test_room_api(hass, hass_ws_client):
    wled = {"data": {"host": "127.0.0.1", "led_count": 300, "mode": "loop", **LAYOUT},
            "subentry_type": "wled", "title": "Tray", "unique_id": None}
    lamp = {"data": {"entity_id": ["light.lamp"], "region": "all", "rate": 2, "transition": 0, "restore": False},
            "subentry_type": "light", "title": "Lamp", "unique_id": None}
    entry = MockConfigEntry(domain=DOMAIN, version=2, unique_id=DOMAIN, data={}, subentries_data=[wled, lamp])
    entry.add_to_hass(hass)
    assert await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done()
    ws = await hass_ws_client(hass)

    await ws.send_json({"id": 1, "type": "syncbox_wled/room/get"})
    r = await ws.receive_json()
    assert r["success"] and r["result"]["room"]["objects"] == []
    outs = {o["type"]: o for o in r["result"]["outputs"]}
    path = outs["wled"]["suggest"][0]
    assert path["closed"] and len(path["points"]) == 4 and path["close_led"] == 276

    room = dict(r["result"]["room"])
    room["objects"] = [
        {"id": "a", "output": outs["wled"]["id"], "kind": "path", "points": path["points"],
         "closed": True, "close_led": 276},
        {"id": "b", "output": outs["light"]["id"], "kind": "point", "channel": None, "x": 0, "y": 2, "z": 0},
    ]
    await ws.send_json({"id": 2, "type": "syncbox_wled/room/save", "room": room})
    assert (await ws.receive_json())["success"]
    engine = entry.runtime_data
    by_type = {type(o).__name__: o for o in engine.outputs}
    assert by_type["WledOutput"].room is not None and len(by_type["WledOutput"].room.leds) == 277
    assert by_type["LightOutput"].room == (0.0, 1.0)

    await ws.send_json({"id": 3, "type": "syncbox_wled/room/save",
                        "room": {**room, "objects": [{"id": "c", "output": "x", "kind": "path", "points": []}]}})
    assert not (await ws.receive_json())["success"]

    await ws.send_json({"id": 4, "type": "syncbox_wled/room/live"})
    assert (await ws.receive_json())["success"]
    ev = await ws.receive_json()
    assert ev["type"] == "event" and ev["event"]["streaming"] is False

    # placements survive a reload
    assert await hass.config_entries.async_reload(entry.entry_id)
    await hass.async_block_till_done()
    assert any(type(o).__name__ == "LightOutput" and o.room == (0.0, 1.0) for o in entry.runtime_data.outputs)
    await hass.config_entries.async_unload(entry.entry_id)


async def test_room_add_output(hass, hass_ws_client):
    hass.states.async_set("light.porch", "on", {"supported_color_modes": ["xy"], "friendly_name": "Porch"})
    hass.states.async_set("light.plain", "on", {"supported_color_modes": ["brightness"], "friendly_name": "Plain"})
    entry = MockConfigEntry(domain=DOMAIN, version=2, unique_id=DOMAIN, data={})
    entry.add_to_hass(hass)
    assert await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done()
    ws = await hass_ws_client(hass)

    await ws.send_json({"id": 1, "type": "syncbox_wled/room/get"})
    cands = (await ws.receive_json())["result"]["candidates"]
    assert [l["entity_id"] for l in cands["lights"]] == ["light.porch"]  # colour lights only, any area

    await ws.send_json({"id": 2, "type": "syncbox_wled/room/add_output", "kind": "light", "entity_id": ["light.porch"]})
    r = await ws.receive_json()
    assert r["success"] and r["result"]["title"] == "Porch"
    with patch("custom_components.syncbox_wled.config_flow._wled_info",
               return_value={"name": "Fridge", "leds": {"count": 30}}):
        await ws.send_json({"id": 3, "type": "syncbox_wled/room/add_output", "kind": "wled", "host": "10.9.9.7"})
        assert (await ws.receive_json())["success"]
    with patch("custom_components.syncbox_wled.config_flow._wled_info", return_value=None):
        await ws.send_json({"id": 4, "type": "syncbox_wled/room/add_output", "kind": "wled", "host": "10.9.9.6"})
        assert not (await ws.receive_json())["success"]
    await hass.async_block_till_done()
    entry = hass.config_entries.async_get_entry(entry.entry_id)
    assert sorted(s.subentry_type for s in entry.subentries.values()) == ["light", "wled"]
    assert len(entry.runtime_data.outputs) == 2

    # place the porch light against the left wall
    lid = next(s for s in entry.subentries.values() if s.subentry_type == "light").subentry_id
    await ws.send_json({"id": 5, "type": "syncbox_wled/room/save", "room": {
        "width": 5, "depth": 4, "height": 2.5,
        "objects": [{"id": "p", "output": lid, "kind": "point", "channel": None, "x": 0, "y": 1, "z": 1.25}]}})
    assert (await ws.receive_json())["success"]
    light = entry.runtime_data.output(lid)
    assert light.room == (0.0, 0.5)
    # the WLED isn't on the plan, so it stays idle while a layout exists
    wled_out = next(o for o in entry.runtime_data.outputs if o.subentry_id != lid)
    assert wled_out.idle and not light.idle
    await hass.config_entries.async_unload(entry.entry_id)


async def test_diagnostics_redacts_hue_keys(hass):
    from custom_components.syncbox_wled.diagnostics import async_get_config_entry_diagnostics
    from homeassistant.config_entries import ConfigSubentryData

    entry = MockConfigEntry(domain=DOMAIN, version=2, unique_id=DOMAIN, data={}, subentries_data=[
        ConfigSubentryData(data={"hue_host": "1.2.3.4", "hue_app_key": "secret-app", "hue_client_key": "secret-client",
                                 "hue_entertainment_config": "x", "hue_overrides": ""},
                           subentry_type="hue", title="Hue", unique_id=None)])
    entry.add_to_hass(hass)
    diag = await async_get_config_entry_diagnostics(hass, entry)
    text = str(diag)
    assert "secret-app" not in text and "secret-client" not in text and "1.2.3.4" in text


async def test_twinkly_output_added_from_card(hass, hass_ws_client):
    entry = MockConfigEntry(domain=DOMAIN, version=2, unique_id=DOMAIN, data={})
    entry.add_to_hass(hass)
    assert await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done()
    ws = await hass_ws_client(hass)
    with patch("custom_components.syncbox_wled.config_flow._twinkly_info",
               return_value={"device_name": "Twinkly_tree", "number_of_led": 600}):
        await ws.send_json({"id": 1, "type": "syncbox_wled/room/add_output", "kind": "twinkly", "host": "10.9.9.9"})
        r = await ws.receive_json()
    assert r["success"] and r["result"]["title"] == "Twinkly_tree"
    await hass.async_block_till_done()
    entry = hass.config_entries.async_get_entry(entry.entry_id)
    out = entry.runtime_data.outputs[0]
    assert type(out).__name__ == "TwinklyOutput" and out.host == "10.9.9.9" and out.mapping == "side"
    await ws.send_json({"id": 2, "type": "syncbox_wled/room/get"})
    item = (await ws.receive_json())["result"]["outputs"][0]
    assert item["type"] == "twinkly" and item["suggest"][0]["kind"] == "point"
    await hass.config_entries.async_unload(entry.entry_id)


async def test_receiver_is_not_reachable_from_the_network(hass):
    entry = MockConfigEntry(domain=DOMAIN, version=2, unique_id=DOMAIN, data={})
    entry.add_to_hass(hass)
    assert await hass.config_entries.async_setup(entry.entry_id)
    assert entry.runtime_data._rx_transport.get_extra_info("sockname")[0] == "127.0.0.1"
    await hass.config_entries.async_unload(entry.entry_id)


async def test_second_box_does_not_change_the_colours(hass, caplog):
    from custom_components.syncbox_wled.engine import _Listener
    from custom_components.syncbox_wled.protocol import Frame

    entry = MockConfigEntry(domain=DOMAIN, version=2, unique_id=DOMAIN, data={})
    entry.add_to_hass(hass)
    assert await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done()
    red, blue = (Frame(6, 4, ((c),) * 24) for c in ((255, 0, 0), (0, 0, 255)))

    def send(frame, ip):
        with patch("custom_components.syncbox_wled.engine.decode", return_value=frame):
            _Listener(entry.runtime_data._got_frame).datagram_received(b"", (ip, 19875))

    for _ in range(5):
        send(red, "10.0.0.1")
        send(blue, "10.0.0.2")
        assert entry.runtime_data.frame is red
    assert caplog.text.count("Another sync box is broadcasting from 10.0.0.2") == 1

    # choose the other box in the options: the entry reloads and follows it
    r = await hass.config_entries.options.async_init(entry.entry_id)
    bad = await hass.config_entries.options.async_configure(r["flow_id"], {"box_ip": "nope"})
    assert bad["errors"] == {"box_ip": "bad_ip"}
    r = await hass.config_entries.options.async_configure(r["flow_id"], {"box_ip": "10.0.0.2"})
    assert r["type"] is FlowResultType.CREATE_ENTRY
    await hass.async_block_till_done()
    send(red, "10.0.0.1")
    assert entry.runtime_data.frame is None
    send(blue, "10.0.0.2")
    assert entry.runtime_data.frame is blue

    # clearing it goes back to the first box heard
    r = await hass.config_entries.options.async_init(entry.entry_id)
    await hass.config_entries.options.async_configure(r["flow_id"], {})
    await hass.async_block_till_done()
    assert entry.options == {} and entry.runtime_data.sources.box_ip is None
    await hass.config_entries.async_unload(entry.entry_id)
