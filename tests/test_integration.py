"""End-to-end tests inside a real (in-process) Home Assistant core.

Run with pytest-homeassistant-custom-component on Python 3.13+.
"""
import asyncio
import json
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


@pytest.fixture(autouse=True)
def isolated_receiver(monkeypatch, request):
    """Never listen on the LAN: a real sync box nearby would feed its frames into the tests."""
    from custom_components.syncbox_wled import engine

    async def _open(self):
        if not request.node.get_closest_marker("loopback_udp"):
            return
        sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        sock.bind(("127.0.0.1", engine.PORT))
        self.transport, _ = await asyncio.get_running_loop().create_datagram_endpoint(
            lambda: engine._Listener(self.dispatch), sock=sock)

    monkeypatch.setattr(engine.BoxReceiver, "_open", _open)


def test_card_cache_version_matches_manifest():
    root = Path(__file__).parent.parent / "custom_components" / DOMAIN
    version = json.loads((root / "manifest.json").read_text(encoding="utf-8"))["version"]
    assert f"?v={version}" in (root / "room.py").read_text(encoding="utf-8")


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


@pytest.mark.loopback_udp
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

    assert "zones" in ev["event"]  # existing TV card clients
    await ws.send_json({"id": 5, "type": "syncbox_wled/room/live", "colours": False})
    assert (await ws.receive_json())["success"]
    event = await ws.receive_json()
    assert event["id"] == 5 and "zones" not in event["event"]
    assert event["event"]["trial"] == 0 and "area" in event["event"]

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


async def test_boxes_by_ip(hass, hass_ws_client):
    from custom_components.syncbox_wled.protocol import Frame

    flows = hass.config_entries.flow
    first = await flows.async_init(DOMAIN, context={"source": "user"})
    a = (await flows.async_configure(first["flow_id"], {"name": "Den"}))["result"]
    await hass.async_block_till_done()
    second = await flows.async_init(DOMAIN, context={"source": "user"})
    assert second["errors"]["base"] == "pin_first"
    opts = hass.config_entries.options
    form = await opts.async_init(a.entry_id)
    await opts.async_configure(form["flow_id"], {"box_ip": "10.0.0.1"})
    await hass.async_block_till_done()
    for ip, reason in [("", "ip_required"), ("10.0.0.1", "duplicate_ip"), ("no", "bad_ip")]:
        result = await flows.async_configure(second["flow_id"], {"box_ip": ip})
        assert result["errors"]["box_ip"] == reason
    b = (await flows.async_configure(second["flow_id"], {"box_ip": "10.0.0.2", "name": "Loft"}))["result"]
    await hass.async_block_till_done()
    form = await opts.async_init(a.entry_id)
    assert (await opts.async_configure(form["flow_id"], {}))["errors"]["box_ip"] == "ip_required"
    assert (await opts.async_configure(form["flow_id"], {"box_ip": "10.0.0.2"}))["errors"]["box_ip"] == "duplicate_ip"
    ws = await hass_ws_client(hass)
    await ws.send_json({"id": 1, "type": "syncbox_wled/boxes"})
    assert {e["name"]: e["ip"] for e in (await ws.receive_json())["result"]} == {"Den": "10.0.0.1", "Loft": "10.0.0.2"}
    receiver = a.runtime_data.receiver
    assert b.runtime_data.receiver is receiver
    red, blue = (Frame(6, 4, (c,) * 24) for c in ((255, 0, 0), (0, 0, 255)))
    receiver.dispatch(red, "10.0.0.1")
    receiver.dispatch(blue, "10.0.0.2")
    assert a.runtime_data.frame is red and b.runtime_data.frame is blue
    await hass.config_entries.async_unload(a.entry_id)
    receiver.dispatch(red, "10.0.0.2")
    assert b.runtime_data.frame is red
    await hass.config_entries.async_unload(b.entry_id)
    assert not receiver.engines and receiver.transport is None


async def test_area_presets(hass):
    entry = MockConfigEntry(domain=DOMAIN, version=2, data={}, subentries_data=[
        {"data": {"entity_id": ["light.lamp"], "region": "left"}, "subentry_type": "light",
         "title": "Desk", "unique_id": None},
    ])
    entry.add_to_hass(hass)
    assert await hass.config_entries.async_setup(entry.entry_id)
    lamp = next(iter(entry.subentries))
    flows = hass.config_entries.subentries
    with patch("custom_components.syncbox_wled.config_flow._hue_areas", return_value={"a": "Movie", "b": "Party"}):
        for area in ("a", "b"):
            r = await flows.async_init((entry.entry_id, "hue"), context={"source": "user"})
            fid = r["flow_id"]
            await flows.async_configure(fid, {"hue_host": "10.0.0.1", "hue_app_key": "k", "hue_client_key": "00"*16})
            r = await flows.async_configure(fid, {"hue_entertainment_config": area, "customize": True})
            assert r["step_id"] == "preset"
            r = await flows.async_configure(fid, {"include": area == "a", "level": 35})
            assert r["type"] is FlowResultType.CREATE_ENTRY
            await hass.async_block_till_done()
    engine = entry.runtime_data
    a, b = engine.presets
    eid = _uid_entity(hass, "select", f"{entry.entry_id}_hue_area")
    assert hass.states.get(eid).state == "Hue Movie"
    assert [engine.level(sid) for sid in (lamp, a, b)] == [35, 100, 0]
    with patch.object(engine.output(a), "stop") as stop:
        await hass.services.async_call("select", "select_option", {"entity_id": eid, "option": "Hue Party"}, blocking=True)
        stop.assert_awaited_once()
    assert [engine.level(sid) for sid in (lamp, a, b)] == [0, 0, 100]
    assert engine.output(lamp).enabled and engine.output(lamp).brightness == 100
    await hass.config_entries.async_reload(entry.entry_id)
    await hass.async_block_till_done()
    assert entry.runtime_data.area == b
    await hass.config_entries.async_unload(entry.entry_id)


async def test_wled_picker_device_name_and_host(hass):
    from homeassistant.helpers import device_registry as dr

    wled = MockConfigEntry(domain="wled", title="WLED", data={"host": "192.0.2.45"})
    wled.add_to_hass(hass)
    registry = dr.async_get(hass)
    device = registry.async_get_or_create(config_entry_id=wled.entry_id, identifiers={("wled", "ring")})
    registry.async_update_device(device.id, name_by_user="Shelf Strip")
    entry = MockConfigEntry(domain=DOMAIN, version=2, data={})
    entry.add_to_hass(hass)
    assert await hass.config_entries.async_setup(entry.entry_id)
    form = await hass.config_entries.subentries.async_init((entry.entry_id, "wled"), context={"source": "user"})
    schema = form["data_schema"]
    assert schema.schema["host"].config["options"] == [{"value": "192.0.2.45 (Shelf Strip)", "label": "Shelf Strip (192.0.2.45)"}]
    assert schema({"host": "manual.local", "mode": "segments"})["host"] == "manual.local"
    await hass.config_entries.async_unload(entry.entry_id)


async def test_card_registration(hass):
    from types import SimpleNamespace
    from unittest.mock import AsyncMock
    from homeassistant.components.lovelace.resources import ResourceStorageCollection
    from custom_components.syncbox_wled.room import CARD_URL, _register_card

    resources = ResourceStorageCollection(hass, SimpleNamespace(async_load=AsyncMock(return_value={})))
    with patch.dict(hass.data, {"lovelace": SimpleNamespace(resources=resources)}):
        await _register_card(hass)
        await _register_card(hass)
        item, = resources.async_items()
        assert item["type"] == "module" and item["url"].startswith(CARD_URL + "?v=")
        await resources.async_update_item(item["id"], {"url": CARD_URL + "?v=old"})
        await _register_card(hass)
        assert list(resources.async_items()) == [item]


async def test_local_routes_keep_original_data(hass, hass_ws_client):
    from custom_components.syncbox_wled.hue_output import HueOutput, strip_groups
    from unittest.mock import Mock

    base = "0-4 left"
    entry = MockConfigEntry(domain=DOMAIN, version=2, data={}, subentries_data=[
        {"data": {"host": "127.0.0.1", "led_count": 5, "mode": "segments", "segments": base},
         "subentry_type": "wled", "title": "Strip", "unique_id": None},
        {"data": {"hue_host": "127.0.0.1", "hue_app_key": "k", "hue_client_key": "00"*16,
                  "hue_entertainment_config": "cinema", "hue_overrides": "9=right"},
         "subentry_type": "hue", "title": "Cinema", "unique_id": None},
        {"data": {"entity_id": ["light.lamp"], "region": "right"},
         "subentry_type": "light", "title": "Lamp", "unique_id": None},
    ])
    entry.add_to_hass(hass)
    assert await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done()
    engine = entry.runtime_data
    strip, hue, lamp = engine.outputs
    assert isinstance(hue, HueOutput)
    ws = await hass_ws_client(hass)
    hue.channel_info = [
        {"channel": ch, "name": "Bar", "position": {"x": i-1, "y": 0, "z": 0},
         "members": [{"index": i, "service": {"rid": "bar"}}]} for i, ch in [(2, 9), (0, 7), (1, 3)]
    ]
    hue._live_strips = strip_groups(hue.channel_info)
    hue._channels = {7: (-1, 0), 3: (0, 0), 9: (1, 0)}
    hue._stream = Mock()
    await ws.send_json({"type": "syncbox_wled/room/get", "id": 1})
    data = (await ws.receive_json())["result"]
    assert data["outputs"][1]["strips"] == {"bar": [7,3,9]}
    room = data["room"]
    assert not room["pause_unplaced"]
    w = {"output": strip.subentry_id, "id": "a", "kind": "path", "mapping": "configured",
         "points": [{"x": 0, "y": 0, "z": 1, "led": 0}, {"x": 2, "y": 0, "z": 1, "led": 4}]}
    h = {**w, "id": "b", "output": hue.subentry_id, "service": "bar", "area": "cinema", "channels": [7,3,9],
         "points": [{**w["points"][0], "led": i} for i in range(3)]}
    l = {"output": lamp.subentry_id, "id": "c", "kind": "point", "x": 0, "y": 2, "z": 1, "mapping": "configured"}
    room["objects"] = [w,h,l]
    zones = [(255, 0, 0), (0, 0, 0), (0, 0, 0), (0, 0, 0), (0, 0, 0), (0, 0, 255)]*4

    async def save(i, valid=True):
        await ws.send_json({"type": "syncbox_wled/room/save", "id": i, "room": room})
        reply = await ws.receive_json()
        assert reply["success"] == valid, reply

    def frame():
        hue._last_send = 0
        hue.update(zones, 6, 4, 1, True)
        return hue._stream.send.call_args.args[0]

    await save(2)
    assert not any(o.room for o in engine.outputs)
    for obj in room["objects"]:
        obj.update(mapping="zones", cells=[0,5])
    await save(3)
    assert strip.room.render(zones,6,4)[6:9] == bytes([127,0,127])
    assert frame() == {7: (255,0,0), 3: (127,0,127), 9: (0,0,255)}
    assert lamp.room and not lamp.idle
    for obj in room["objects"]:
        obj["cells"] = [5,0]
    await save(4)
    assert strip.room.render(zones,6,4)[:3] == bytes([0,0,255])
    assert frame()[9] == (255,0,0)
    w.update(mapping="advanced", segments="1-2 right")
    h.update(mapping="advanced", segments="0-1 top R>L")
    await save(5)
    assert strip.room.render(zones,6,4) == bytes([255,0,0,0,0,255,0,0,255,255,0,0,255,0,0])
    assert frame() == {7:(0,0,255), 3:(255,0,0), 9:(0,0,255)}
    w["segments"] = "0-5 right"
    await save(6,False)
    assert engine.room["objects"][0]["segments"] == "1-2 right"
    w["segments"] = "1-2 right"
    for obj in room["objects"]:
        obj["mapping"] = "configured"
    await save(7)
    assert not any(o.room for o in engine.outputs) and not hue.strips
    assert entry.subentries[strip.subentry_id].data["segments"] == base and hue.overrides == {9:"right"}
    assert frame()[9] == (0,0,255)
    h.update(gain=60)
    await save(8)
    assert frame()[9] == (0,0,153)
    hue._live_strips = {}
    assert frame()[9] == (0,0,255)  # a remapped channel cannot inherit old gain
    await hass.config_entries.async_reload(entry.entry_id)
    await hass.async_block_till_done()
    assert entry.runtime_data.room["objects"][0]["cells"] == [5,0]
    assert entry.runtime_data.room["objects"][0]["segments"] == "1-2 right"
    await hass.config_entries.async_unload(entry.entry_id)


async def test_wled_selected_and_typed_address(hass):
    MockConfigEntry(domain="wled", title="Steps", data={"host":"10.0.0.1"}).add_to_hass(hass)
    entry=MockConfigEntry(domain=DOMAIN,version=2,data={})
    entry.add_to_hass(hass)
    assert await hass.config_entries.async_setup(entry.entry_id)
    flows=hass.config_entries.subentries
    for host in ["10.0.0.1 (Steps)", "10.0.0.1"]:
        form=await flows.async_init((entry.entry_id,"wled"),context={"source":"user"})
        with patch("custom_components.syncbox_wled.config_flow._wled_info",return_value={"leds":{"count":50}}) as info:
            r=await flows.async_configure(form["flow_id"],{"host":host,"mode":"segments"})
            assert r["description_placeholders"]["controller"]=="10.0.0.1 (Steps)"
            info.assert_awaited_once_with(hass,"10.0.0.1")
    await hass.config_entries.async_unload(entry.entry_id)


async def test_segments_preview_and_walls(hass, hass_ws_client):
    entry = MockConfigEntry(domain=DOMAIN, version=2, data={})
    entry.add_to_hass(hass)
    assert await hass.config_entries.async_setup(entry.entry_id)
    ws = await hass_ws_client(hass)
    preview = {"type": "syncbox_wled/room/segments", "count": 7}
    await ws.send_json({**preview, "id": 1, "text": "0-3 top R>L\n4-6 left B>T"})
    result = (await ws.receive_json())["result"]
    assert result[0]["cells"] == [5, 4, 3, 2, 1, 0] and result[1]["cells"] == [18, 12, 6, 0]
    await ws.send_json({**preview, "id": 2, "text": "0-7 all"})
    assert not (await ws.receive_json())["success"]
    room = {"width": 5, "depth": 4, "height": 3, "viewer": {"x": 1, "y": 2}, "objects": [],
            "walls": [{"x": x, "y": y} for x, y in [(0, 0), (5, 0), (5, 2), (2, 2), (2, 4), (0, 4)]]}
    await ws.send_json({"type": "syncbox_wled/room/save", "id": 3, "room": room})
    assert (await ws.receive_json())["success"]
    room["walls"][1]["x"] = 20
    await ws.send_json({"type": "syncbox_wled/room/save", "id": 4, "room": room})
    assert not (await ws.receive_json())["success"]
    assert entry.runtime_data.room["walls"][1]["x"] == 5
    await hass.config_entries.async_unload(entry.entry_id)


async def test_layout_snapshots_and_mounting(hass, hass_ws_client):
    entry = MockConfigEntry(domain=DOMAIN, version=2, data={})
    entry.add_to_hass(hass)
    assert await hass.config_entries.async_setup(entry.entry_id)
    ws = await hass_ws_client(hass)
    seq = 0

    async def send(endpoint, valid=True, **fields):
        nonlocal seq
        seq += 1
        await ws.send_json({"id": seq, "entry_id": entry.entry_id, "type": f"{DOMAIN}/room/{endpoint}", **fields})
        reply = await ws.receive_json()
        assert reply["success"] == valid, reply
        return reply.get("result")

    original = (await send("get"))["room"]
    draft = {**original, "guides": True, "snap_height": True,
             "tv": {"x": 2, "y": 0, "width": 1.44, "angle": 0, "bottom": 0.91},
             "objects": [{"kind":"point", "output":"lamp", "id":"first", "x": 1, "y":0.2, "z":1.72,
                          "follow_tv":True, "mapping":"zones", "cells":[0,1]}]}
    assert (await send("save", room=draft, as_name="Movie"))["layouts"] == ["Movie"]
    assert entry.runtime_data.room == original
    await send("save", room=original, as_name="movie", valid=False)
    await send("save", room=original, as_name="Before first edit", valid=False)
    await send("save", room={**draft, "tv":{**draft["tv"], "bottom":2.0}}, valid=False)
    await send("save", room=draft)
    assert entry.runtime_data.room == draft
    await send("save", room={**draft, "snap_height":False})
    assert await hass.config_entries.async_reload(entry.entry_id)
    await hass.async_block_till_done()
    assert (await send("layout", name="Movie", action="preview"))["room"] == draft
    assert (await send("layout", name="Before first edit", action="preview"))["room"] == original
    assert not entry.runtime_data.room["snap_height"]
    await send("layout", name="Before first edit", action="delete", valid=False)
    revision = (await send("get"))["revision"]
    await send("layout", name="Movie", action="delete", preview_revision=revision - 1, valid=False)
    assert (await send("layout", name="Movie", action="preview"))["room"] == draft
    await send("layout", name="Movie", action="delete", preview_revision=revision)
    assert (await send("get"))["layouts"] == ["Before first edit"]
    await send("save", room=original)
    assert entry.runtime_data.room == original
    await hass.config_entries.async_unload(entry.entry_id)


async def test_tv_controls_independent(hass):
    entries = []
    for i in range(2):
        source = f"light.tv_{i}"
        hass.states.async_set(source, "on", {"brightness": 191})
        entry = MockConfigEntry(domain=DOMAIN, version=2, data={}, unique_id=f"box{i}",
                                options={"box_ip":f"10.1.0.{i+1}", "tv_sync": source})
        entry.add_to_hass(hass)
        assert await hass.config_entries.async_setup(entry.entry_id)
        entries.append(entry)
    one, two = [e.runtime_data for e in entries]

    async def switch(key, enabled):
        eid = _uid_entity(hass, "switch", f"{entries[0].entry_id}_{key}")
        await hass.services.async_call("switch", "turn_on" if enabled else "turn_off",
                                       {"entity_id":eid}, blocking=True)

    async def source(state, brightness):
        hass.states.async_set("light.tv_0", state, {"brightness":brightness})
        await hass.async_block_till_done()

    await switch("sync", False)
    await switch("stop_with_tv", True)
    await switch("follow_brightness", True)
    await source("off", 0)
    await source("on", 191)
    assert not one.enabled
    await switch("sync", True)
    assert one.tv_reference==75
    await source("on", 166)
    assert one.balance==pytest.approx(.9) and two.balance==1
    await source("on", 204)
    assert one.balance==1
    await source("off", 0)
    assert not one.enabled and two.enabled and one.tv_reference is None
    await switch("start_with_tv", True)
    await source("on", 166)
    assert one.enabled and one.tv_reference==65
    await source("unavailable", 0)
    assert one.enabled
    await switch("follow_brightness",False)
    assert one.balance==1
    for entry in entries:
        await hass.config_entries.async_unload(entry.entry_id)


async def test_replace_preview_and_box_numbers(hass, hass_ws_client):
    from custom_components.syncbox_wled.room import async_load_room

    entries = [MockConfigEntry(domain=DOMAIN, version=2, title=title, data={})
               for title in ("Den", "Bedroom")]
    first, other = entries
    ws = await hass_ws_client(hass)
    seq = 0

    async def request(entry, endpoint, valid=True, **fields):
        nonlocal seq
        seq += 1
        await ws.send_json({"id": seq, "entry_id": entry.entry_id, "type": f"{DOMAIN}/room/{endpoint}", **fields})
        reply = await ws.receive_json()
        assert reply["success"] == valid, reply
        return reply.get("result")

    for entry in entries:
        entry.add_to_hass(hass)
        assert await hass.config_entries.async_setup(entry.entry_id)
        await hass.async_block_till_done()
        initial = await request(entry, "get")
        assert initial["numbers"] == {key: _uid_entity(hass, "number", f"{entry.entry_id}_{key}")
                                      for key in ("smoothing", "snap")}
        original = initial["room"]
        await request(entry, "save", room=original)
        named = dict(original, tags=["Film"], guides=True)
        await request(entry, "save", room=named, as_name="Movie")

    preview = await request(first, "layout", name="Movie", action="preview")
    replacement = dict(as_name="Movie", replace_name="Movie", preview_revision=preview["revision"])
    ring = {"id": "loop", "output": "strip", "kind": "path", "mapping": "zones", "cells": [0, 5],
            "closed": True, "close_led": 88,
            "ring": {"wall": True, "width": 1, "depth": 1, "locked": True, "facing": 0,
                     "axis": "horizontal", "start": 0, "reverse": False},
            "points": [{"x": x, "y": 2, "z": z, "led": led} for x, z, led in
                       [(1, 1.5, 19), (1.5, 1, 36), (1, .5, 53), (.5, 1, 70)]]}
    updated = dict(original, guides=False, objects=[ring])
    for invalid in ({"replace_name": "movie"}, {"trial": True}, {"as_name": "Other"},
                    {"as_name": "Before first edit", "replace_name": "Before first edit"},
                    {"as_name": "@area:abc", "replace_name": "@area:abc"}):
        await request(first, "save", valid=False, room=updated, **(replacement | invalid))
    await request(first, "save", valid=False, room=updated, replace_name="Movie")
    result = await request(first, "save", room=updated, **replacement)
    assert result["tags"]["Movie"] == ["Film"]
    await request(first, "save", valid=False, room=named, **replacement)  # stale editor
    assert first.runtime_data.room == original == await async_load_room(hass, first.entry_id)
    assert await hass.config_entries.async_reload(first.entry_id)
    await hass.async_block_till_done()
    saved = await request(first, "layout", name="Movie", action="preview")
    assert saved["room"] == dict(updated, tags=["Film"])
    assert (await request(other, "layout", name="Movie", action="preview"))["room"] == named
    assert (await request(first, "layout", name="Before first edit", action="preview"))["room"] == original
    cleared = await request(first, "save", room=dict(updated, tags=[]),
                            **(replacement | {"preview_revision": saved["revision"]}))
    assert cleared["tags"]["Movie"] == []
    ids = (await request(first, "get"))["numbers"]
    for key, value in (("smoothing", 0.25), ("snap", 135)):
        await hass.services.async_call("number", "set_value", {"entity_id": ids[key], "value": value}, blocking=True)
        assert getattr(first.runtime_data, key) == value
        assert getattr(other.runtime_data, key) != value
    for entry in entries:
        await hass.config_entries.async_unload(entry.entry_id)


async def test_temporary_light_tests_do_not_change_sync_or_fake_reception(hass, hass_ws_client):
    from custom_components.syncbox_wled.protocol import Frame
    from custom_components.syncbox_wled.room import async_load_room

    entry = MockConfigEntry(domain=DOMAIN, version=2, data={}, subentries_data=[
        {"data": {"entity_id": ["light.one"], "region": "all"},
         "subentry_type": "light", "title": "Lamp", "unique_id": None}])
    entry.add_to_hass(hass)
    assert await hass.config_entries.async_setup(entry.entry_id)
    ws = await hass_ws_client(hass)
    engine = entry.runtime_data
    original = engine.room
    master = _uid_entity(hass, "switch", f"{entry.entry_id}_sync")
    output = engine.outputs[0]
    seq = 0

    async def send(error=None, **fields):
        nonlocal seq
        seq += 1
        await ws.send_json({"id": seq, "entry_id": entry.entry_id, "type": f"{DOMAIN}/room/save",
                            "room": original, "trial": True, **fields})
        reply = await ws.receive_json()
        if error:
            assert reply["error"]["code"] == error
            assert not engine.trial
        else:
            assert reply["success"], reply
            return reply["result"]

    await send("invalid", trial=False, trial_mode="rainbow")
    await send("no_frames")
    with patch.object(output, "update") as update, patch.object(output, "stop") as stop:
        assert (await send(trial_mode="rainbow"))["mode"] == "rainbow"
        engine._tick()
        zones, cols, rows, _, live = update.call_args.args
        assert live and (cols, rows) == (6, 4) and len(set(zones)) == 24
        assert not engine.streaming and engine.frame is None and engine.zones is None
        output.enabled = False
        engine._tick()
        assert not update.call_args.args[-1]
        output.enabled = True
        engine.trial["timer"]._callback()
        await hass.async_block_till_done()
        stop.assert_awaited_once()
        assert not engine.trial and engine.room == original
        await hass.services.async_call("switch", "turn_off", {"entity_id": master}, blocking=True)
        engine._got_frame(Frame(6, 4, ((255, 0, 0),) * 24), "192.0.2.1")
        await send("sync_off")
        await send(trial_mode="temporary_live")
        engine._tick()
        assert not engine.enabled and update.call_args.args[-1]
        assert list(update.call_args.args[0][0]) == [255, 0, 0]
        await hass.services.async_call("switch", "turn_off", {"entity_id": master}, blocking=True)
        engine._tick()
        assert not engine.trial and not engine.enabled and not update.call_args.args[-1]
        assert engine.room == original == await async_load_room(hass, entry.entry_id)
        trial = await send(trial_mode="rainbow")
        await ws.send_json({"id": seq + 1, "entry_id": entry.entry_id, "type": f"{DOMAIN}/room/trial",
                            "token": trial["token"], "keep": True})
        result = await ws.receive_json()
        assert result["success"] and "Before first edit" in result["result"]["layouts"]
        engine._tick()
        assert not engine.enabled and not engine.trial and not update.call_args.args[-1]
        assert engine.room == original == await async_load_room(hass, entry.entry_id)
    await hass.config_entries.async_unload(entry.entry_id)


async def test_layout_trial_and_selector(hass, hass_ws_client):
    from custom_components.syncbox_wled.room import async_load_room
    entry = MockConfigEntry(domain=DOMAIN, version=2, data={}, subentries_data=[
        {"data": {"entity_id": ["light.one"], "region": "all"},
         "subentry_type":"light", "title":"Lamp", "unique_id":None}])
    entry.add_to_hass(hass)
    assert await hass.config_entries.async_setup(entry.entry_id)
    ws = await hass_ws_client(hass)
    engine = entry.runtime_data
    sid = next(iter(entry.subentries))
    original = engine.room
    draft = {**original, "levels":{sid:60}}
    seq = 0
    async def send(endpoint, **kwargs):
        nonlocal seq
        seq += 1
        await ws.send_json({"id":seq, "type":f"{DOMAIN}/room/{endpoint}", "entry_id":entry.entry_id, **kwargs})
        reply=await ws.receive_json()
        assert reply["success"], reply
        return reply.get("result")

    await send("save", room=draft, as_name="Night")
    await hass.async_block_till_done()
    select = _uid_entity(hass,"select",f"{entry.entry_id}_hue_area")
    assert "Night · CUSTOM" in hass.states.get(select).attributes["options"]
    tagged = await send("layout", name="Night", action="tags", tags=["Movie", "Evening"])
    assert tagged["tags"]["Night"] == ["Movie", "Evening"]
    assert (await send("get"))["tags"] == tagged["tags"] and engine.room == original
    with patch.object(type(engine), "streaming", True):
        trial = await send("save", room=draft, trial=True)
        assert engine.level(sid)==60 and await async_load_room(hass,entry.entry_id)==original
        await send("trial", token=trial["token"], keep=False)
        assert engine.level(sid)==100
        await send("identify", output=sid)
        assert engine.output(sid).identify_until > 0
        await send("save", room=draft, trial=True)
        engine.trial["timer"]._callback()
        await hass.async_block_till_done()
        assert not engine.trial and engine.room==original
        trial = await send("save", room=draft, trial=True)
        await send("trial",token=trial["token"],keep=True)
        assert (await async_load_room(hass,entry.entry_id))["levels"]=={sid:60}
    # The option already shown keeps the live plan. Moving away from it applies at once.
    for option, level in [("Configured outputs",60), ("Night · CUSTOM",60), ("Configured outputs",100)]:
        await hass.services.async_call("select","select_option",{"entity_id":select,"option":option},blocking=True)
        assert engine.level(sid)==level
    await hass.config_entries.async_unload(entry.entry_id)


async def test_hue_reference_tracks_positions_without_a_bridge_write():
    from custom_components.syncbox_wled.hue_output import HueOutput
    from unittest.mock import Mock
    hue = HueOutput("room","Movie",None,"host","app","key","id")
    hue._stream = Mock()
    hue.active = True
    channel = {"channel_id":1,"position":{"x":-1,"y":0,"z":1},
               "members":[{"service":{"rid":"lamp"},"index":0}]}
    hue._set_channels([channel])
    def render():
        hue._last_send = 0
        hue.update([(200,0,0)]*5+[(0,0,220)]+[(0,0,0)]*18,6,4,1,True)
        return hue._stream.send.call_args.args[0][1]
    assert render() == (200,0,0)
    channel["position"] = {"x":1,"y":0,"z":1}
    with patch.object(hue, "_api", return_value={"data":[{"channels":[channel]}]}) as api:
        await hue._refresh_positions()
        api.assert_awaited_once_with("GET")
    assert render() == (0,0,220)
    hue.expected = {1:"lamp:0"}
    hue.gains = {1:50}
    hue.room = {1:(0,0)}
    assert render() == (100,0,0)
    hue.members = {1:"other:0"}
    assert render() == (0,0,220)


async def test_external_source_options(hass):
    entry = MockConfigEntry(domain=DOMAIN, version=2, data={}, options={"box_ip":"10.1.0.3"})
    entry.add_to_hass(hass)
    assert await hass.config_entries.async_setup(entry.entry_id)
    flow = hass.config_entries.options
    dialog = await flow.async_init(entry.entry_id)
    result = await flow.async_configure(dialog["flow_id"], {"box_ip":"10.1.0.3","tv_sync":"switch.tv",
                                                            "tv_brightness":"number.dim"})
    assert result["type"] is FlowResultType.CREATE_ENTRY
    await hass.async_block_till_done()
    assert entry.options["tv_sync"] == "switch.tv" and entry.options["tv_brightness"]=="number.dim"
    await hass.config_entries.async_unload(entry.entry_id)


def test_wled_live_side_calibration():
    from unittest.mock import Mock
    from custom_components.syncbox_wled.outputs import WledOutput
    mapper = Mock()
    mapper.render.return_value = bytes([8, 12, 18])*530
    with patch("custom_components.syncbox_wled.outputs.socket.socket"):
        out = WledOutput("w", "Frame", "127.0.0.1", 530, mapper)
    out.check_section = True
    out.identify_range = (0,129)
    out.identify_until = 104
    def render(now):
        with patch("custom_components.syncbox_wled.outputs.time.monotonic",return_value=now):
            out.update([],6,4,1,True)
        packets=out._tx.sendto.call_args_list
        data=b"".join(c.args[0][10:] for c in packets)
        out._tx.sendto.reset_mock()
        return data
    data=render(100)
    assert data[:3]==bytes([255,255,255])
    assert data[3:129*3]==bytes([0,240,170])*128
    assert data[129*3:130*3]==bytes([255,100,0])
    assert data[130*3:]==mapper.render.return_value[130*3:]
    assert render(105) == mapper.render.return_value


@pytest.fixture
async def room_box(hass, hass_ws_client):
    """One box with a lamp, plus a websocket helper that returns the whole reply."""
    entry = MockConfigEntry(domain=DOMAIN, version=2, data={}, subentries_data=[
        {"data": {"entity_id": ["light.one"], "region": "all"}, "subentry_type": "light", "title": "Lamp", "unique_id": None}])
    entry.add_to_hass(hass)
    assert await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done()
    ws = await hass_ws_client(hass)
    seq = 0

    async def send(endpoint, **fields):
        nonlocal seq
        seq += 1
        await ws.send_json({"id": seq, "entry_id": entry.entry_id, "type": f"{DOMAIN}/room/{endpoint}", **fields})
        return await ws.receive_json()

    base = (await send("get"))["result"]["room"]

    def plan(x):
        return {**base, "objects": [{"kind": "point", "output": next(iter(entry.subentries)), "id": "a",
                                     "x": x, "y": 1, "z": 1, "mapping": "zones", "cells": [0]}]}

    yield entry, send, base, plan
    await hass.config_entries.async_unload(entry.entry_id)


async def test_stale_tab_is_refused_after_a_reload(hass, room_box):
    entry, send, _, plan = room_box
    await send("save", room=plan(1), as_name="Movie")
    old = (await send("layout", name="Movie", action="preview"))["result"]["revision"]
    await hass.config_entries.async_reload(entry.entry_id)
    await hass.async_block_till_done()
    new = (await send("layout", name="Movie", action="preview"))["result"]["revision"]
    replace = {"as_name": "Movie", "replace_name": "Movie"}
    assert (await send("save", room=plan(2), preview_revision=new, **replace))["success"]
    assert (await send("save", room=plan(3), preview_revision=old, **replace))["error"]["code"] == "changed"
    assert (await send("layout", name="Movie", action="delete", preview_revision=old))["error"]["code"] == "changed"
    assert (await send("layout", name="Movie", action="preview"))["result"]["room"]["objects"][0]["x"] == 2


async def test_apply_notices_a_newer_live_layout(hass, room_box):
    from custom_components.syncbox_wled.room import async_load_room
    entry, send, _, plan = room_box
    seen = (await send("get"))["result"]["live_revision"]
    # Saving a preset elsewhere is no reason to stop an apply.
    await send("save", room=plan(9), as_name="Other")
    first = await send("save", room=plan(2), live_revision=seen)
    assert first["success"] and first["result"]["live_revision"] != seen
    for extra in ({}, {"trial": True, "trial_mode": "rainbow"}):
        assert (await send("save", room=plan(3), live_revision=seen, **extra))["error"]["code"] == "live_changed"
    assert not entry.runtime_data.trial
    assert (await async_load_room(hass, entry.entry_id))["objects"][0]["x"] == 2
    assert (await send("save", room=plan(4)))["success"]  # callers without the field keep working


async def test_replaced_live_layout_stays_recoverable(hass, room_box):
    from homeassistant.exceptions import HomeAssistantError
    from custom_components.syncbox_wled.room import PREVIOUS_LAYOUT, async_load_room
    entry, send, base, plan = room_box
    select = _uid_entity(hass, "select", f"{entry.entry_id}_hue_area")

    async def choose(option):
        await hass.services.async_call("select", "select_option", {"entity_id": select, "option": option}, blocking=True)

    async def live_x():
        return [o["x"] for o in (await async_load_room(hass, entry.entry_id))["objects"]]

    await send("save", room=base)
    await send("save", room=plan(1), as_name="Movie")
    await send("save", room=plan(2))
    await hass.async_block_till_done()
    await choose("Configured outputs")  # already selected
    assert await live_x() == [2]
    assert PREVIOUS_LAYOUT not in (await send("get"))["result"]["layouts"]

    await choose("Movie · CUSTOM")
    assert await live_x() == [1]
    kept = await send("layout", name=PREVIOUS_LAYOUT, action="preview")
    assert [o["x"] for o in kept["result"]["room"]["objects"]] == [2]
    await choose("Configured outputs")  # Movie already holds this plan, so the backup is left alone
    assert await live_x() == []
    kept = await send("layout", name=PREVIOUS_LAYOUT, action="preview")
    assert [o["x"] for o in kept["result"]["room"]["objects"]] == [2]

    assert not any(PREVIOUS_LAYOUT in o for o in hass.states.get(select).attributes["options"])
    with pytest.raises(HomeAssistantError):
        await hass.data["select"].get_entity(select).async_select_option(f"{PREVIOUS_LAYOUT} · CUSTOM")
    assert not (await send("layout", name=PREVIOUS_LAYOUT, action="delete"))["success"]
    assert not (await send("save", room=base, as_name="previous LIVE layout"))["success"]
    await send("save", room=kept["result"]["room"])
    assert await live_x() == [2]


async def test_box_is_followed_to_a_new_address(hass):
    from custom_components.syncbox_wled.const import CONF_BOX_IP, CONF_FOLLOW_BOX
    entry = MockConfigEntry(domain=DOMAIN, version=2, title="Studio", data={}, options={CONF_BOX_IP: "192.0.2.10"})
    parked = MockConfigEntry(domain=DOMAIN, version=2, data={}, options={CONF_BOX_IP: "192.0.2.12"},
                             disabled_by=config_entries.ConfigEntryDisabler.USER)
    for item in (entry, parked):
        item.add_to_hass(hass)
    assert await hass.config_entries.async_setup(entry.entry_id)
    assert entry.runtime_data.on_moved is None  # off unless chosen
    flow = await hass.config_entries.options.async_init(entry.entry_id)
    await hass.config_entries.options.async_configure(flow["flow_id"], {CONF_BOX_IP: "192.0.2.10", CONF_FOLLOW_BOX: True})
    await hass.async_block_till_done()
    engine = entry.runtime_data
    engine.on_moved("192.0.2.12")  # another entry's box, even though that entry is disabled
    assert entry.options[CONF_BOX_IP] == "192.0.2.10"
    engine.on_moved("192.0.2.11")
    await hass.async_block_till_done()
    assert dict(entry.options) == {CONF_BOX_IP: "192.0.2.11", CONF_FOLLOW_BOX: True}
    assert entry.runtime_data is not engine and entry.runtime_data.sources.box_ip == "192.0.2.11"
    await hass.config_entries.async_unload(entry.entry_id)


def test_a_moved_box_needs_a_single_clear_answer():
    from custom_components.syncbox_wled.engine import BoxReceiver, SyncEngine
    receiver = BoxReceiver()
    den, studio = (SyncEngine(lambda: None, ip, receiver) for ip in ("192.0.2.10", "192.0.2.20"))
    receiver.engines = {den, studio}

    def hear(start, stop, *ips):
        for t in range(start, stop):
            for ip in ips:
                for engine in receiver.engines:
                    engine.sources.accept(ip, float(t))

    hear(0, 50, "192.0.2.10", "192.0.2.21")
    assert receiver.moved_to(studio, 50.0) is None  # not silent for long enough yet
    hear(50, 70, "192.0.2.10", "192.0.2.21")
    assert receiver.moved_to(studio, 70.0) == "192.0.2.21"
    assert receiver.moved_to(den, 70.0) is None
    hear(70, 95, "192.0.2.10", "192.0.2.21", "192.0.2.30")
    assert receiver.moved_to(studio, 95.0) is None  # two candidates
    hear(95, 170, "192.0.2.21")
    assert receiver.moved_to(studio, 170.0) is None  # both boxes silent: whose is it?
    hear(170, 175, "192.0.2.10", "192.0.2.21")
    assert receiver.moved_to(studio, 175.0) == "192.0.2.21"
    hear(175, 180, "192.0.2.20")
    assert receiver.moved_to(studio, 180.0) is None  # it came back
