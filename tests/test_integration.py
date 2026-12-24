"""End-to-end tests inside a real (in-process) Home Assistant core.

Run with pytest-homeassistant-custom-component on Python 3.13+.
"""
import asyncio
import json
import os
import socket
from contextlib import asynccontextmanager, contextmanager
from pathlib import Path
from unittest.mock import patch

import pytest

pytest.importorskip("pytest_homeassistant_custom_component")

from homeassistant import config_entries  # noqa: E402
from homeassistant.config_entries import ConfigEntryState  # noqa: E402
from homeassistant.data_entry_flow import FlowResultType  # noqa: E402
from homeassistant.exceptions import HomeAssistantError  # noqa: E402
from homeassistant.helpers import config_validation as cv, entity_registry as er  # noqa: E402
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


def _fresh(entry, endpoint, fields):
    """Add the versions an up-to-date card sends. Pass None to leave one out."""
    engine = entry.runtime_data
    if endpoint == "save":
        fields = {"live_revision": engine.live_revision, "preview_revision": engine.revision, **fields}
    elif endpoint == "layout" and fields.get("action") != "preview":
        fields = {"preview_revision": engine.revision, **fields}
    return {k: v for k, v in fields.items() if v is not None}


def _backup(result, title):
    """The id of the newest recovery copy with this title."""
    return next(b["id"] for b in result["backups"] if b["title"] == title)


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
    restore = async_mock_service(hass, "light", "turn_off")
    hass.states.async_set("light.lamp", "off", {"supported_color_modes": ["rgb"]})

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
    assert not restore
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
    assert restore and restore[0].data["entity_id"] == ["light.lamp"]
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
    await ws.send_json({"id": 2, "type": "syncbox_wled/room/save", **_fresh(entry, "save", {"room": room})})
    assert (await ws.receive_json())["success"]
    engine = entry.runtime_data
    by_type = {type(o).__name__: o for o in engine.outputs}
    assert by_type["WledOutput"].room is not None and len(by_type["WledOutput"].room.leds) == 277
    assert by_type["LightOutput"].room == (0.0, 1.0)

    await ws.send_json({"id": 3, "type": "syncbox_wled/room/save", "live_revision": entry.runtime_data.live_revision,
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
    await ws.send_json({"id": 5, "type": "syncbox_wled/room/save", "live_revision": entry.runtime_data.live_revision, "room": {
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
        await ws.send_json({"type": "syncbox_wled/room/save", "id": i, **_fresh(entry, "save", {"room": room})})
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
    await ws.send_json({"type": "syncbox_wled/room/save", "id": 3, **_fresh(entry, "save", {"room": room})})
    assert (await ws.receive_json())["success"]
    room["walls"][1]["x"] = 20
    await ws.send_json({"type": "syncbox_wled/room/save", "id": 4, **_fresh(entry, "save", {"room": room})})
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
        await ws.send_json({"id": seq, "entry_id": entry.entry_id, "type": f"{DOMAIN}/room/{endpoint}",
                            **_fresh(entry, endpoint, fields)})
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
    first = _backup(await send("get"), "Before first edit")
    assert (await send("layout", backup=first, action="preview"))["room"] == original
    assert not entry.runtime_data.room["snap_height"]
    await send("layout", backup=first, action="delete", valid=False)
    revision = (await send("get"))["revision"]
    await send("layout", name="Movie", action="delete", preview_revision="old", valid=False)
    assert (await send("layout", name="Movie", action="preview"))["room"] == draft
    await send("layout", name="Movie", action="delete", preview_revision=revision)
    assert (await send("get"))["layouts"] == []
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
        await ws.send_json({"id": seq, "entry_id": entry.entry_id, "type": f"{DOMAIN}/room/{endpoint}",
                            **_fresh(entry, endpoint, fields)})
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
    await request(first, "save", valid=False, room=updated, as_name="Movie", replace_name="Movie",
                  preview_revision=None)
    result = await request(first, "save", room=updated, **replacement)
    assert result["tags"]["Movie"] == ["Film"]
    await request(first, "save", valid=False, room=named, **replacement)  # stale editor
    assert first.runtime_data.room == original == await async_load_room(hass, first.entry_id)
    assert await hass.config_entries.async_reload(first.entry_id)
    await hass.async_block_till_done()
    saved = await request(first, "layout", name="Movie", action="preview")
    assert saved["room"] == dict(updated, tags=["Film"])
    assert (await request(other, "layout", name="Movie", action="preview"))["room"] == named
    backup = _backup(saved, "Before first edit")
    assert (await request(first, "layout", backup=backup, action="preview"))["room"] == original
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
                            **_fresh(entry, "save", {"room": original, "trial": True, **fields})})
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
        assert result["success"] and _backup(result["result"], "Before first edit")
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
    hass.states.async_set("light.one", "off", {"supported_color_modes": ["rgb"]})
    original = engine.room
    draft = {**original, "levels":{sid:60}}
    seq = 0
    async def send(endpoint, **kwargs):
        nonlocal seq
        seq += 1
        await ws.send_json({"id":seq, "type":f"{DOMAIN}/room/{endpoint}", "entry_id":entry.entry_id,
                            **_fresh(entry, endpoint, kwargs)})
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


LAMP = {"data": {"entity_id": ["light.one"], "region": "all"}, "subentry_type": "light", "title": "Lamp", "unique_id": None}


def _hue(name):
    data = {"hue_host": "192.0.2.20", "hue_app_key": "k", "hue_client_key": "00" * 16, "hue_entertainment_config": f"cfg-{name}"}
    return {"data": {**data, "preset": {}}, "subentry_type": "hue", "title": f"Hue {name}", "unique_id": None}


@asynccontextmanager
async def _box(hass, hass_ws_client, *subentries):
    """One box, plus a websocket helper that returns the whole reply."""
    for domain, service in (("scene", "create"), ("scene", "turn_on"), ("light", "turn_on")):
        async_mock_service(hass, domain, service)
    entry = MockConfigEntry(domain=DOMAIN, version=2, data={}, subentries_data=subentries)
    entry.add_to_hass(hass)
    assert await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done()
    ws = await hass_ws_client(hass)
    seq = 0

    async def send(endpoint, **fields):
        nonlocal seq
        seq += 1
        await ws.send_json({"id": seq, "entry_id": entry.entry_id, "type": f"{DOMAIN}/room/{endpoint}",
                            **_fresh(entry, endpoint, fields)})
        return await ws.receive_json()

    base = (await send("get"))["result"]["room"]

    def plan(x):
        return {**base, "objects": [{"kind": "point", "output": next(iter(entry.subentries)), "id": "a",
                                     "x": x, "y": 1, "z": 1, "mapping": "zones", "cells": [0]}]}

    yield entry, send, base, plan
    await hass.config_entries.async_unload(entry.entry_id)


@pytest.fixture
async def room_box(hass, hass_ws_client):
    async with _box(hass, hass_ws_client, LAMP) as box:
        yield box


@pytest.fixture
async def hue_box(hass, hass_ws_client):
    """The same box with two Hue areas. No bridge is contacted."""
    from custom_components.syncbox_wled import room
    from custom_components.syncbox_wled.hue_output import HueOutput
    with patch.object(room, "_describe_outputs", return_value=[]), patch.object(HueOutput, "update"):
        async with _box(hass, hass_ws_client, LAMP, _hue("A"), _hue("B")) as box:
            yield box


def _state(hass_storage, entry):
    return hass_storage[f"{DOMAIN}.rooms.{entry.entry_id}"]["data"]


def _x(room):
    return [o["x"] for o in room["objects"]]


async def _previews(send, result):
    """Every recovery copy, newest first, as (title, room)."""
    return [(b["title"], (await send("layout", backup=b["id"], action="preview"))["result"]["room"])
            for b in result["backups"]]


async def _choose(hass, entry, option):
    select = _uid_entity(hass, "select", f"{entry.entry_id}_hue_area")
    await hass.services.async_call("select", "select_option", {"entity_id": select, "option": option}, blocking=True)


async def test_versions_survive_reloads_and_never_repeat(hass, room_box):
    entry, send, _, plan = room_box
    await send("save", room=plan(1), as_name="Movie")
    before = (await send("get"))["result"]
    await hass.config_entries.async_reload(entry.entry_id)
    await hass.async_block_till_done()
    after = (await send("get"))["result"]
    # Nothing changed, so an open card is still up to date.
    assert (after["revision"], after["live_revision"]) == (before["revision"], before["live_revision"])
    replace = {"as_name": "Movie", "replace_name": "Movie", "preview_revision": before["revision"]}
    assert (await send("save", room=plan(2), **replace))["success"]
    with patch("time.time", return_value=1000.0):  # a clock that starts in the past
        await hass.config_entries.async_reload(entry.entry_id)
        await hass.async_block_till_done()
    await send("save", room=plan(5), as_name="Other")
    assert (await send("save", room=plan(3), **replace))["error"]["code"] == "changed"
    old = {"name": "Movie", "preview_revision": before["revision"]}
    assert (await send("layout", action="delete", **old))["error"]["code"] == "changed"
    assert (await send("layout", action="tags", tags=["x"], **old))["error"]["code"] == "changed"
    assert _x((await send("layout", name="Movie", action="preview"))["result"]["room"]) == [2]
    entry.runtime_data.revision = entry.runtime_data.live_revision = "drifted"
    got = (await send("get"))["result"]
    assert (got["revision"], got["live_revision"]) == (entry.runtime_data.revision, entry.runtime_data.live_revision)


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
    assert _x(await async_load_room(hass, entry.entry_id)) == [2]
    # Applying the plan that is already live changes nothing, so nobody else is warned.
    again = await send("save", room=plan(2))
    assert again["result"]["live_revision"] == first["result"]["live_revision"]


async def test_cards_without_versions_must_reload(hass, room_box):
    entry, send, _, plan = room_box
    await send("save", room=plan(1), as_name="Movie")
    none = {"preview_revision": None, "live_revision": None}
    replies = [await send("save", room=plan(2), **none),
               await send("save", room=plan(2), trial=True, trial_mode="rainbow", **none),
               await send("save", room=plan(2), as_name="Movie", replace_name="Movie", **none),
               await send("layout", name="Movie", action="tags", tags=["x"], preview_revision=None),
               await send("layout", name="Movie", action="delete", preview_revision=None)]
    assert [r["error"]["code"] for r in replies] == ["outdated"] * 5
    # The numbers sent by the 0.6.4b8 card are understood, and never match.
    assert (await send("save", room=plan(2), live_revision=1798000000000))["error"]["code"] == "live_changed"
    assert _x((await send("layout", name="Movie", action="preview"))["result"]["room"]) == [1]
    assert entry.runtime_data.room["objects"] == [] and not entry.runtime_data.trial


async def test_saving_a_new_name_does_not_refresh_a_stale_card(hass, room_box):
    entry, send, _, plan = room_box
    await send("save", room=plan(1), as_name="Movie")
    seen = entry.runtime_data.revision
    await send("save", room=plan(2), as_name="Movie", replace_name="Movie")
    assert (await send("save", room=plan(1), as_name="Copy", preview_revision=seen))["result"]["stale"]
    assert not (await send("save", room=plan(1), as_name="Copy 2"))["result"]["stale"]


async def test_upgrade_keeps_a_preset_called_like_a_backup(hass, hass_storage, room_box):
    entry, send, base, plan = room_box
    old_live = {**plan(1), "active_copy": "Night"}
    old_presets = {"Before first edit": base, "Previous live layout": {**plan(4), "tags": ["Mine"]},
                   "previous LIVE layout ": plan(6), "Night": plan(7)}
    legacy = {f"{DOMAIN}.room.{entry.entry_id}": old_live, f"{DOMAIN}.layouts.{entry.entry_id}": old_presets}
    hass_storage.pop(f"{DOMAIN}.rooms.{entry.entry_id}", None)
    for key, data in legacy.items():
        hass_storage[key] = {"version": 1, "minor_version": 1, "key": key, "data": data}
    legacy = json.loads(json.dumps(legacy))
    await hass.config_entries.async_reload(entry.entry_id)
    await hass.async_block_till_done()
    got = (await send("get"))["result"]
    assert got["layouts"] == ["Previous live layout", "previous LIVE layout ", "Night"]
    assert got["tags"]["Previous live layout"] == ["Mine"]
    assert "active_copy" not in got["room"]  # Night was changed after it was applied
    assert f"{DOMAIN}.rooms.{entry.entry_id}" not in hass_storage  # looking changes nothing
    options = hass.states.get(_uid_entity(hass, "select", f"{entry.entry_id}_hue_area")).attributes["options"]
    assert "Previous live layout · CUSTOM" in options

    result = (await send("save", room=plan(2)))["result"]
    assert [(t, _x(r)) for t, r in await _previews(send, result)] == [
        ("Previous live layout", [1]), ("Before first edit", [])]
    assert _x((await send("layout", name="Previous live layout", action="preview"))["result"]["room"]) == [4]
    # The user's preset still behaves like one.
    await _choose(hass, entry, "Previous live layout · CUSTOM")
    assert _x(entry.runtime_data.room) == [4]
    assert (await send("save", room=plan(5), as_name="Previous live layout", replace_name="Previous live layout"))["success"]
    assert (await send("layout", name="Previous live layout", action="delete"))["success"]
    # New presets can't take a backup's name, and older versions still find their own files.
    for name in ("previous live LAYOUT", "Before first edit"):
        assert not (await send("save", room=base, as_name=name))["success"]
    assert {k: hass_storage[k]["data"] for k in legacy} == legacy


async def test_replaced_live_layouts_stay_recoverable(hass, room_box):
    from custom_components.syncbox_wled.layout_store import KEEP_PREVIOUS
    entry, send, base, plan = room_box

    async def kept():
        return [r for t, r in await _previews(send, (await send("get"))["result"]) if t == "Previous live layout"]

    await send("save", room=base)
    # Size, level, wall and TV changes count, even with nothing placed.
    sid = next(iter(entry.subentries))
    walls = [{"x": x, "y": y} for x, y in ((0, 0), (5, 0), (5, 4), (0, 4))]
    variants = [{"width": 8}, {"levels": {sid: 33}}, {"walls": walls}, {"tv": {"x": 1, "y": 0, "angle": 0, "width": 1}}]
    for variant in variants:
        assert (await send("save", room={**base, **variant}))["success"]
    await send("save", room=plan(1), as_name="Movie")
    await send("save", room=plan(2))
    assert [any(all(r.get(k) == v for k, v in variant.items()) for r in await kept()) for variant in variants] == [True] * 4

    await hass.async_block_till_done()
    count = len(await kept())
    await _choose(hass, entry, "Configured outputs")  # already selected
    assert _x(entry.runtime_data.room) == [2] and len(await kept()) == count
    await _choose(hass, entry, "Movie · CUSTOM")
    assert _x(entry.runtime_data.room) == [1] and _x((await kept())[0]) == [2]
    await _choose(hass, entry, "Configured outputs")  # Movie still holds this plan, so no copy is needed
    assert _x(entry.runtime_data.room) == [] and _x((await kept())[0]) == [2]

    # Switching back and forth never pushes out a plan with lights in it.
    for i in range(KEEP_PREVIOUS + 2):
        await send("save", room={**base, "width": 5 + i})
        await _choose(hass, entry, "Movie · CUSTOM")
    copies = await kept()
    assert len(copies) == KEEP_PREVIOUS and [2] in [_x(r) for r in copies]

    # Applying the oldest copy itself works, and what it replaced is kept in turn.
    await send("save", room=plan(3))
    oldest = (await kept())[-1]
    assert (await send("save", room=oldest))["success"]
    assert _x((await kept())[0]) == [3]
    with pytest.raises(HomeAssistantError):
        await _choose(hass, entry, "Previous live layout · CUSTOM")
    some = _backup((await send("get"))["result"], "Previous live layout")
    for action in ("delete", "tags"):
        assert not (await send("layout", backup=some, action=action))["success"]


@pytest.mark.parametrize("failure", ["swallowed", "raised", "read_only"])
async def test_failed_writes_change_nothing(hass, hass_storage, room_box, failure):
    from homeassistant.helpers.storage import Store
    from homeassistant.util.file import WriteError
    entry, send, _, plan = room_box
    await send("save", room=plan(1), as_name="Movie")
    await send("save", room=plan(2))
    await send("save", room=plan(3))
    engine = entry.runtime_data
    stored, room = json.dumps(_state(hass_storage, entry)), engine.room
    before = (await send("get"))["result"]
    await hass.async_block_till_done()

    write = Store._async_write_data

    async def broken(self, data):
        if self.key != _combined(entry):
            return await write(self, data)
        if failure != "read_only":
            raise WriteError("disk full") if failure == "swallowed" else OSError("disk gone")

    with patch.object(Store, "_async_write_data", broken):
        trial = (await send("save", room=plan(4), trial=True, trial_mode="rainbow"))["result"]
        replies = [await send("trial", token=trial["token"], keep=True),
                   await send("save", room=plan(4)),
                   await send("save", room=plan(4), as_name="New"),
                   await send("save", room=plan(4), as_name="Movie", replace_name="Movie"),
                   await send("layout", name="Movie", action="tags", tags=["x"]),
                   await send("layout", name="Movie", action="delete")]
        assert ["could not save" in r["error"]["message"] for r in replies] == [True] * 6
        assert {r["error"]["code"] for r in replies} == {"not_saved"}
        with pytest.raises(HomeAssistantError):
            await _choose(hass, entry, "Movie · CUSTOM")
    assert json.dumps(_state(hass_storage, entry)) == stored
    assert engine.room is room and not engine.trial and engine.layout_names == ["Movie"]
    assert (await send("get"))["result"] == before
    assert (await send("save", room=plan(4), live_revision=before["live_revision"]))["success"]  # the draft still works


async def test_active_name_follows_the_content(hass, room_box):
    entry, send, _, plan = room_box
    select = _uid_entity(hass, "select", f"{entry.entry_id}_hue_area")

    async def shown():
        await hass.async_block_till_done()
        return hass.states.get(select).state

    await send("save", room=plan(1), as_name="Movie")
    seen = entry.runtime_data.revision
    await send("save", room=plan(2), as_name="Movie", replace_name="Movie")
    # Opened before Movie changed: applying it is allowed, calling it Movie is not.
    await send("save", room=plan(1), source_name="Movie", preview_revision=seen)
    assert _x(entry.runtime_data.room) == [1] and await shown() == "Configured outputs"
    await send("save", room=plan(2), source_name="Movie", preview_revision=seen)
    assert await shown() == "Movie · CUSTOM"
    live = entry.runtime_data.live_revision
    await send("layout", name="Movie", action="tags", tags=["Film"])
    assert await shown() == "Movie · CUSTOM"
    await send("save", room=plan(3), as_name="Movie", replace_name="Movie")
    assert await shown() == "Configured outputs"  # the lights still show the old version
    await _choose(hass, entry, "Movie · CUSTOM")
    await send("layout", name="Movie", action="delete")
    await send("save", room=plan(8), as_name="Movie")
    assert await shown() == "Configured outputs"
    await hass.config_entries.async_reload(entry.entry_id)
    assert await shown() == "Configured outputs" and live != entry.runtime_data.live_revision


async def test_keep_reports_its_own_version(hass, room_box):
    from custom_components.syncbox_wled import room as api
    from custom_components.syncbox_wled.layout_store import async_load_state
    entry, send, _, plan = room_box
    trial = (await send("save", room=plan(1), trial=True, trial_mode="rainbow"))["result"]
    commit = api.commit_room
    waiting = []

    async def second_writer():
        async with api._layout_lock(hass, entry.entry_id):
            await commit(hass, entry, api._ROOM(plan(5)), await async_load_state(hass, entry.entry_id))

    async def commit_with_queue(*args):
        waiting.append(hass.async_create_task(second_writer()))
        await asyncio.sleep(0)
        await commit(*args)

    with patch.object(api, "commit_room", commit_with_queue):
        kept = (await send("trial", token=trial["token"], keep=True))["result"]
        await asyncio.gather(*waiting)
    assert _x(entry.runtime_data.room) == [5]
    assert kept["live_revision"] != entry.runtime_data.live_revision
    assert (await send("save", room=plan(2), live_revision=kept["live_revision"]))["error"]["code"] == "live_changed"


async def test_moved_box_is_only_suggested(hass):
    from homeassistant.components.repairs import DOMAIN as REPAIRS
    from homeassistant.helpers import issue_registry as ir
    from homeassistant.setup import async_setup_component
    from custom_components.syncbox_wled.const import CONF_BOX_IP
    from custom_components.syncbox_wled.repairs import async_create_fix_flow
    assert await async_setup_component(hass, REPAIRS, {})
    entry = MockConfigEntry(domain=DOMAIN, version=2, title="Studio", data={},
                            options={CONF_BOX_IP: "192.0.2.10", "tv_sync": "light.tv"})
    parked = MockConfigEntry(domain=DOMAIN, version=2, data={}, options={CONF_BOX_IP: "192.0.2.12"},
                             disabled_by=config_entries.ConfigEntryDisabler.USER)
    for item in (entry, parked):
        item.add_to_hass(hass)
    assert await hass.config_entries.async_setup(entry.entry_id)
    engine, options = entry.runtime_data, dict(entry.options)
    issues = ir.async_get(hass)

    def issue():
        return issues.async_get_issue(DOMAIN, f"box_moved_{entry.entry_id}")

    engine.on_sources({"192.0.2.12"}, True)  # a disabled entry's box
    assert not issue()
    engine.on_sources({"192.0.2.11"}, True)
    assert issue() and entry.options == options  # nothing moves by itself
    engine.on_sources(set(), True)
    assert issue()  # still there if the box is switched off before anyone looks
    engine.on_sources(set(), False)
    assert not issue()  # it came back

    engine.on_sources({"192.0.2.11", "192.0.2.13"}, True)
    flow = await async_create_fix_flow(hass, issue().issue_id, issue().data)
    flow.hass = hass
    form = await flow.async_step_init()
    assert form["data_schema"].schema[CONF_BOX_IP].config["options"] == ["192.0.2.11", "192.0.2.13"]
    assert (await flow.async_step_confirm({CONF_BOX_IP: "192.0.2.12"}))["errors"] == {"base": "gone"}
    assert (await flow.async_step_confirm({CONF_BOX_IP: "192.0.2.13"}))["type"] is FlowResultType.CREATE_ENTRY
    await hass.async_block_till_done()
    assert dict(entry.options) == {**options, CONF_BOX_IP: "192.0.2.13"}
    assert entry.runtime_data is not engine and entry.runtime_data.sources.box_ip == "192.0.2.13" and not issue()
    assert (await flow.async_step_init())["reason"] == "gone"
    await hass.config_entries.async_unload(entry.entry_id)


def test_moved_box_candidates():
    from custom_components.syncbox_wled.engine import BoxReceiver, SyncEngine
    old, new, stranger = "192.0.2.20", "192.0.2.21", "192.0.2.30"

    def run(*heard):
        """Play (sender, first second, last second) into two boxes, then ask about both at 100 s."""
        receiver = BoxReceiver()
        den, studio = (SyncEngine(lambda: None, ip, receiver) for ip in ("192.0.2.10", old))
        receiver.engines = {den, studio}
        for t in range(101):
            for engine in receiver.engines:
                for ip, start, stop in heard:
                    if start <= t <= stop:
                        engine.sources.accept(ip, float(t))
        return receiver.check(den, 100.0), receiver.check(studio, 100.0)

    den = ("192.0.2.10", 0, 100)
    assert run(den, (old, 0, 100), (new, 0, 100)) == ((set(), False), (set(), False))
    assert run(den, (old, 0, 30), (new, 40, 100)) == ((set(), False), ({new}, True))
    assert run(den, (old, 0, 60), (new, 65, 100))[1] == (set(), False)  # not silent for long enough yet
    assert run(den, (old, 0, 30), (new, 90, 100))[1] == (set(), True)  # not steady yet
    assert run(den, (old, 0, 30), (stranger, 0, 100))[1] == (set(), True)  # was there all along
    assert run(den, (old, 0, 30), (stranger, 0, 50), (stranger, 70, 100))[1] == (set(), True)  # a short dropout
    assert run(den, (new, 0, 5), (old, 6, 30), (new, 70, 100))[1] == ({new}, True)  # back at an older address
    # The first box stops, then the second one moves. Both are asked about, neither is changed.
    assert run(("192.0.2.10", 0, 10), (old, 0, 35), (new, 36, 100)) == (({new}, True), ({new}, True))


async def test_state_on_real_files(hass, tmp_path, monkeypatch):
    """The test kit keeps every Store in memory. Use an unpatched copy of the module to reach the disk."""
    import importlib.util
    from homeassistant.helpers import storage
    from custom_components.syncbox_wled import layout_store
    from custom_components.syncbox_wled.layout_store import (
        LayoutDamagedError, LayoutUnconfirmedError, async_load_state, async_save_state,
    )
    spec = importlib.util.spec_from_file_location("homeassistant.helpers.unpatched_storage", storage.__file__)
    real = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(real)
    monkeypatch.setattr(layout_store, "Store", real.Store)
    hass.config.config_dir = str(tmp_path)
    folder = tmp_path / ".storage"
    folder.mkdir()
    old = {"version": 1, "minor_version": 1, "data": {"Movie": {"width": 6, "objects": []}}}
    legacy = folder / f"{DOMAIN}.layouts.box"
    legacy.write_text(json.dumps({**old, "key": legacy.name}), encoding="utf-8")
    text = legacy.read_text(encoding="utf-8")
    hass.data.pop(real.STORAGE_MANAGER, None)  # belongs to the other folder
    state = await async_load_state(hass, "box")
    assert list(state["presets"]) == ["Movie"] and len(list(folder.iterdir())) == 1
    state["presets"]["Night"] = {"width": 7, "objects": []}
    await async_save_state(hass, "box", state)
    assert json.loads((folder / f"{DOMAIN}.rooms.box").read_text(encoding="utf-8"))["data"] == state
    hass.data.pop(real.STORAGE_MANAGER, None)
    assert await async_load_state(hass, "box") == state
    assert legacy.read_text(encoding="utf-8") == text
    # A folder in place of the file makes the operating system refuse the write.
    blocked = folder / f"{DOMAIN}.rooms.other"
    blocked.mkdir()
    (blocked / "x").write_text("", encoding="utf-8")
    monkeypatch.setattr(layout_store, "READ_BACK_DELAYS", (0, 0))
    with pytest.raises(LayoutUnconfirmedError):  # it can't be read either, so nobody knows
        await async_save_state(hass, "other", {**state})
    # After a restart Home Assistant renames a file with invalid JSON and reports no data at all.
    combined = folder / f"{DOMAIN}.rooms.box"
    good = combined.read_text(encoding="utf-8")
    combined.write_text(good[:40], encoding="utf-8")
    rename = os.rename
    monkeypatch.setattr(os, "rename", lambda a, b: rename(a, folder / Path(b).name.replace(":", "-")))  # for Windows
    hass.data.pop(real.STORAGE_MANAGER, None)
    _forget_session(hass)
    for _ in range(2):
        with pytest.raises(LayoutDamagedError):
            await async_load_state(hass, "box")
    assert [f.read_text(encoding="utf-8") for f in folder.glob("*.corrupt.*")] == [good[:40]] and not combined.exists()
    assert legacy.read_text(encoding="utf-8") == text
    combined.write_text(good, encoding="utf-8")
    assert await async_load_state(hass, "box") == state


def _forget_session(hass):
    """What a restart does to the notes kept in memory."""
    for key in ("combined", "files"):
        hass.data.pop((DOMAIN, key), None)


def _combined(entry):
    return f"{DOMAIN}.rooms.{entry.entry_id}"


@contextmanager
def _unreadable_after_write(entry, times):
    """The combined file is written, then can't be read back for the next ``times`` attempts."""
    from homeassistant.helpers.storage import Store
    write, load, left = Store._async_write_data, Store.async_load, 0

    async def wrote(self, data):
        nonlocal left
        await write(self, data)
        if self.key == _combined(entry):
            left = times

    async def read(self):
        nonlocal left
        if self.key == _combined(entry) and left:
            left -= 1
            raise OSError("read failed")
        return await load(self)

    with (patch.object(Store, "_async_write_data", wrote), patch.object(Store, "async_load", read),
          patch("custom_components.syncbox_wled.layout_store.READ_BACK_DELAYS", (0, 0, 0), create=True)):
        yield


async def _change(send, plan, action):
    """One of the four permanent changes, on a box that runs plan(1) and has Movie = plan(5)."""
    if action == "apply":
        return await send("save", room=plan(2))
    if action == "keep":
        trial = (await send("save", room=plan(2), trial=True, trial_mode="rainbow"))["result"]
        return await send("trial", token=trial["token"], keep=True)
    if action == "overwrite":
        return await send("save", room=plan(6), as_name="Movie", replace_name="Movie")
    return await send("layout", name="Movie", action="delete")


@pytest.mark.parametrize("action", ["apply", "keep", "overwrite", "delete"])
async def test_unconfirmed_change_never_splits_file_and_lights(hass, hass_storage, room_box, action):
    from custom_components.syncbox_wled.roommap import source_for
    entry, send, base, fixed = room_box

    def plan(x):  # every plan uses another part of the screen, so the lights show which one runs
        return {**base, "objects": [{**fixed(x)["objects"][0], "cells": [x]}]}

    await send("save", room=plan(5), as_name="Movie")
    await send("save", room=plan(5), source_name="Movie")
    if action in ("apply", "keep"):
        await send("save", room=plan(1))
    before = (await send("get"))["result"]
    with _unreadable_after_write(entry, 3):
        reply = await _change(send, plan, action)
    # Written, but nobody could check. That is neither a success nor a failure.
    assert reply["error"]["code"] == "unconfirmed" and not entry.runtime_data.trial
    # The next card to ask gets one consistent answer: what is stored is what runs, under its own version.
    after = (await send("get"))["result"]
    engine, stored = entry.runtime_data, _state(hass_storage, entry)
    assert after["room"] == stored["live"] == engine.room
    assert (after["revision"], after["live_revision"]) == (engine.revision, engine.live_revision)
    if action in ("apply", "keep"):
        assert _x(engine.room) == [2] and engine.outputs[0].room == source_for(plan(2)["objects"][0], plan(2))
        assert after["live_revision"] != before["live_revision"]
        trial = (await send("save", room=plan(3), trial=True, trial_mode="rainbow"))["result"]
        assert (await send("trial", token=trial["token"], keep=False))["success"] and _x(engine.room) == [2]
    else:
        assert _x(engine.room) == [5] and "active_copy" not in engine.room
        assert after["revision"] != before["revision"] and after["live_revision"] == before["live_revision"]
        assert (after["layouts"], engine.layout_names) == ((["Movie"],) * 2 if action == "overwrite" else ([], []))


@pytest.mark.parametrize("action", ["apply", "keep", "overwrite", "delete"])
async def test_short_read_failure_is_retried(hass, room_box, action):
    entry, send, _, plan = room_box
    await send("save", room=plan(5), as_name="Movie")
    await send("save", room=plan(1))
    with _unreadable_after_write(entry, 2):
        assert (await _change(send, plan, action))["success"]
    assert _x(entry.runtime_data.room) == ([2] if action in ("apply", "keep") else [1])


async def test_nothing_changes_while_the_file_is_unreadable(hass, hass_storage, room_box):
    entry, send, _, plan = room_box
    await send("save", room=plan(1))
    with _unreadable_after_write(entry, 99):
        await send("save", room=plan(2))
        stored = json.dumps(_state(hass_storage, entry))
        replies = [await send("get"), await send("save", room=plan(3)), await send("save", room=plan(3), as_name="New")]
    assert [r["success"] for r in replies] == [False] * 3
    assert json.dumps(_state(hass_storage, entry)) == stored and _x(entry.runtime_data.room) == [1]


_DAMAGE = {
    "missing": None, "empty": {}, "only_live": {"live": {"width": 5, "depth": 4, "height": 2.5, "objects": []}},
    "bad_preset": {"presets": {"Movie": None}}, "bad_live": {"live": {"objects": []}}, "bad_backups": {"backups": [{}]},
    "bad_version": {"live_version": None},
}


@pytest.mark.parametrize("damage", _DAMAGE)
@pytest.mark.parametrize("restart", [False, True])
async def test_lost_or_damaged_layouts_never_revive_old_ones(hass, hass_storage, room_box, damage, restart):
    entry, send, base, plan = room_box
    old = {f"{DOMAIN}.room.{entry.entry_id}": plan(7), f"{DOMAIN}.layouts.{entry.entry_id}": {"Old": plan(7)}}
    for key, data in old.items():
        hass_storage[key] = {"version": 1, "minor_version": 1, "key": key, "data": data}
    await hass.config_entries.async_reload(entry.entry_id)
    assert _x(entry.runtime_data.room) == [7]
    await send("save", room=plan(2))
    await send("save", room=plan(3), as_name="Newer")
    good = json.loads(json.dumps(hass_storage[_combined(entry)]))
    if damage == "missing":
        del hass_storage[_combined(entry)]
    else:
        change = _DAMAGE[damage]
        keep = {} if damage in ("empty", "only_live") else good["data"]
        hass_storage[_combined(entry)] = {**good, "data": {**keep, **change}}
    left = json.dumps(hass_storage.get(_combined(entry)))
    if restart:
        _forget_session(hass)
        await hass.config_entries.async_reload(entry.entry_id)
        assert entry.state is ConfigEntryState.SETUP_ERROR and "backup" in entry.reason
    else:
        replies = [await send("get"), await send("save", room=plan(4)), await send("save", room=plan(4), as_name="Extra"),
                   await send("layout", name="Newer", action="delete")]
        assert ["backup" in r.get("error", {}).get("message", "") for r in replies] == [True] * 4
        assert _x(entry.runtime_data.room) == [2]  # the lights carry on
    assert json.dumps(hass_storage.get(_combined(entry))) == left
    # Putting the file back is all it takes.
    hass_storage[_combined(entry)] = good
    await hass.config_entries.async_reload(entry.entry_id)
    got = (await send("get"))["result"]
    assert _x(got["room"]) == [2] and got["layouts"] == ["Old", "Newer"]


async def test_unreadable_layouts_at_startup_are_retried(hass, room_box):
    entry, send, _, plan = room_box
    await send("save", room=plan(2))
    with _unreadable_after_write(entry, 99):
        await send("save", room=plan(3))
        await hass.config_entries.async_reload(entry.entry_id)
        assert entry.state is ConfigEntryState.SETUP_RETRY
    await hass.config_entries.async_reload(entry.entry_id)
    assert _x(entry.runtime_data.room) == [3]


async def test_no_change_is_accepted_during_shutdown(hass, hass_storage, room_box):
    """Home Assistant puts off writes while it stops, so they can't be checked."""
    from homeassistant.core import CoreState
    entry, send, _, plan = room_box
    await send("save", room=plan(1))
    stored = json.dumps(_state(hass_storage, entry))
    hass.set_state(CoreState.stopping)
    try:
        assert "shutting down" in (await send("save", room=plan(2)))["error"]["message"]
    finally:
        hass.set_state(CoreState.running)
    assert json.dumps(_state(hass_storage, entry)) == stored and _x(entry.runtime_data.room) == [1]


async def test_unusable_old_layout_is_never_written(hass, hass_storage, room_box):
    entry, send, _, plan = room_box
    key = f"{DOMAIN}.layouts.{entry.entry_id}"
    hass_storage[key] = {"version": 1, "minor_version": 1, "key": key, "data": {"Odd": {"width": 5}}}
    assert (await send("get"))["result"]["layouts"] == ["Odd"]
    assert "earlier version" in (await send("save", room=plan(1)))["error"]["message"]
    assert _combined(entry) not in hass_storage and entry.runtime_data.room["objects"] == []
    assert (await send("get"))["success"]


def _running(engine):
    """Everything that decides what the lights do, and the versions announced for it."""
    lamp = engine.outputs[0]
    return (json.dumps(engine.room), engine.area, lamp.idle, lamp.placed, lamp.room, engine.revision, engine.live_revision)


async def _apply_unconfirmed(entry, send, room):
    with _unreadable_after_write(entry, 3):
        assert (await send("save", room=room))["error"]["code"] == "unconfirmed"


async def test_unconfirmed_area_change_is_finished(hue_box):
    entry, send, _, plan = hue_box
    engine = entry.runtime_data
    a, b = engine.presets
    await send("save", room={**plan(1), "area_ref": a})
    await _apply_unconfirmed(entry, send, {**plan(2), "area_ref": b})
    assert engine.area == a and _x(engine.room) == [1]
    assert (await send("get"))["result"]["room"]["area_ref"] == b
    assert engine.area == b and _x(engine.room) == [2]


@pytest.mark.parametrize("gone", ["replaced", "removed"])
async def test_unconfirmed_change_never_targets_another_area(hue_box, gone):
    entry, send, _, plan = hue_box
    engine = entry.runtime_data
    a, b = engine.presets
    await send("save", room={**plan(1), "area_ref": a})
    await _apply_unconfirmed(entry, send, {**plan(2), "area_ref": b})
    before, output, preset = _running(engine), engine.output(b), engine.presets[b]
    if gone == "replaced":
        output.config_id = "cfg-new"
    else:
        engine.outputs.remove(output)
        del engine.presets[b]
    for reply in [await send("get"), await send("save", room=plan(3)), await send("layout", action="preview")]:
        assert reply["error"]["code"] == "damaged" and "Hue area" in reply["error"]["message"]
    assert _running(engine) == before
    # Nothing was given up: with the area back, the change is finished after all.
    if gone == "replaced":
        output.config_id = "cfg-B"
    else:
        engine.outputs.append(output)
        engine.presets[b] = preset
    assert (await send("get"))["success"] and engine.area == b and _x(engine.room) == [2]


@pytest.mark.parametrize("change", ["object", "drawing", "drawing_and_version", "area"])
@pytest.mark.parametrize("trial", [False, True])
async def test_reading_never_applies_an_unexplained_change(hass, hass_storage, hue_box, change, trial):
    """Only a change this integration is waiting for may reach the lights without a restart."""
    entry, send, _, plan = hue_box
    engine = entry.runtime_data
    a, b = engine.presets
    await send("save", room={**plan(1), "area_ref": a, "pause_unplaced": True})
    await send("save", room=plan(5), as_name="Movie")
    before = _running(engine)
    if trial:
        token = (await send("save", room={**plan(4), "area_ref": a}, trial=True, trial_mode="rainbow"))["result"]["token"]
    file = hass_storage[_combined(entry)]
    file["data"] = data = json.loads(json.dumps(file["data"]))
    if change == "object":
        data["live"]["objects"] = [{}]
    elif change == "area":
        data["live"].update(area_ref=b, area_config="cfg-B")
    else:
        data["live"]["objects"][0].update(x=9, cells=[9])
    if change == "drawing_and_version":
        data.update(live_version="other", write="other")
    stored = json.dumps(file)
    replies = [await send("get"), await send("layout", name="Movie", action="delete")]
    if trial:
        replies.append(await send("trial", token=token, keep=True))
    else:
        replies.append(await send("save", room=plan(6)))
        with pytest.raises(HomeAssistantError):
            await _choose(hass, entry, "Hue B")
    assert [r["error"]["code"] for r in replies] == ["damaged"] * 3
    assert _running(engine) == before and json.dumps(hass_storage[_combined(entry)]) == stored and not engine.trial
    # A reload is the user's way to accept the file, unless it can't be used.
    await hass.config_entries.async_reload(entry.entry_id)
    if change == "object":
        assert entry.state is ConfigEntryState.SETUP_ERROR
    else:
        assert entry.runtime_data.room == data["live"] and (await send("get"))["success"]


async def test_unconfirmed_delete_during_a_trial(room_box):
    entry, send, _, plan = room_box
    engine = entry.runtime_data
    await send("save", room=plan(1), as_name="Movie")
    await send("save", room=plan(1), source_name="Movie")
    trial = (await send("save", room=plan(2), trial=True, trial_mode="rainbow"))["result"]
    with _unreadable_after_write(entry, 3):
        assert (await send("layout", name="Movie", action="delete"))["error"]["code"] == "unconfirmed"
    assert (await send("get"))["result"]["layouts"] == [] and engine.trial and _x(engine.room) == [2]
    assert (await send("trial", token=trial["token"], keep=False))["success"]
    assert _x(engine.room) == [1] and "active_copy" not in engine.room


@pytest.mark.parametrize("action", ["apply", "keep", "overwrite", "delete", "select"])
async def test_a_stored_change_is_never_reported_as_failed(hass, hass_storage, room_box, action):
    entry, send, _, plan = room_box
    await send("save", room=plan(5), as_name="Movie")
    await send("save", room=plan(1))
    engine = entry.runtime_data

    def broken():
        raise HomeAssistantError("a listener failed")

    with patch.object(engine, "_on_status", broken):
        if action == "select":
            await _choose(hass, entry, "Movie · CUSTOM")
        else:
            assert (await _change(send, plan, action))["success"]
    stored = _state(hass_storage, entry)
    assert engine.room == stored["live"] and not engine.trial
    assert _x(engine.room) == {"apply": [2], "keep": [2], "select": [5]}.get(action, [1])
    assert (engine.revision, engine.live_revision) == (stored["library_version"], stored["live_version"])


async def test_restore_survives_a_failing_listener(room_box):
    entry, send, _, plan = room_box
    await send("save", room=plan(1))
    trial = (await send("save", room=plan(2), trial=True, trial_mode="rainbow"))["result"]
    with patch.object(entry.runtime_data, "_on_status", side_effect=HomeAssistantError("a listener failed")):
        assert (await send("trial", token=trial["token"], keep=False))["success"]
    assert _x(entry.runtime_data.room) == [1]


def _old_files(hass_storage, entry, live, presets):
    old = {f"{DOMAIN}.room.{entry.entry_id}": live, f"{DOMAIN}.layouts.{entry.entry_id}": presets}
    for key, data in old.items():
        hass_storage[key] = {"version": 1, "minor_version": 1, "key": key, "data": data}
    return json.dumps([hass_storage[k] for k in old]), lambda: json.dumps([hass_storage[k] for k in old])


@pytest.mark.parametrize("restart", [False, True])
async def test_losing_the_first_write_is_never_silent(hass, hass_storage, room_box, restart):
    entry, send, _, plan = room_box
    before, now = _old_files(hass_storage, entry, plan(7), {"Old": plan(7)})
    await hass.config_entries.async_reload(entry.entry_id)
    await _apply_unconfirmed(entry, send, plan(2))
    del hass_storage[_combined(entry)]
    if restart:
        await hass.config_entries.async_reload(entry.entry_id)
        await hass.async_block_till_done()
    # One clear notice. Only that first change can be gone, so the older layouts are the right ones to go on with.
    if not restart:
        lost = await send("save", room=plan(3))
        assert lost["error"]["code"] == "lost" and "last change" in lost["error"]["message"]
        assert _combined(entry) not in hass_storage
    else:
        assert entry.state is ConfigEntryState.SETUP_RETRY and "last change" in entry.reason
        await hass.config_entries.async_reload(entry.entry_id)
    got = (await send("get"))["result"]
    assert _x(got["room"]) == [7] and got["layouts"] == ["Old"] and now() == before
    assert (await send("save", room=plan(3)))["success"]


async def test_first_write_that_failed_can_be_repeated(hass, hass_storage, room_box):
    from homeassistant.helpers.storage import Store
    entry, send, _, plan = room_box
    before, now = _old_files(hass_storage, entry, plan(7), {"Old": plan(7)})
    await hass.config_entries.async_reload(entry.entry_id)
    write = Store._async_write_data

    async def full(self, data):
        if self.key != _combined(entry):
            await write(self, data)

    with patch.object(Store, "_async_write_data", full):
        assert (await send("save", room=plan(2)))["error"]["code"] == "not_saved"
    assert _x((await send("get"))["result"]["room"]) == [7] and now() == before
    assert (await send("save", room=plan(2)))["success"]


async def test_a_dropped_marker_is_written_later(hass, hass_storage, room_box):
    from homeassistant.helpers.storage import Store
    entry, send, _, plan = room_box
    _old_files(hass_storage, entry, plan(7), {"Old": plan(7)})
    await hass.config_entries.async_reload(entry.entry_id)
    marker, write = f"{DOMAIN}.rooms_moved.{entry.entry_id}", Store._async_write_data

    async def drop(self, data):
        if self.key != marker:
            await write(self, data)

    with patch.object(Store, "_async_write_data", drop):
        assert (await send("save", room=plan(2)))["success"]
    assert marker not in hass_storage
    assert (await send("get"))["success"] and marker in hass_storage
    del hass_storage[_combined(entry)]
    _forget_session(hass)
    await hass.config_entries.async_reload(entry.entry_id)
    assert entry.state is ConfigEntryState.SETUP_ERROR and "backup" in entry.reason


@pytest.mark.parametrize("kind", ["room", "layouts", "rooms_moved"])
async def test_old_files_that_cannot_be_read_are_retried(hass, hass_storage, room_box, kind):
    from homeassistant.helpers.storage import Store
    entry, send, _, plan = room_box
    before, now = _old_files(hass_storage, entry, plan(7), {"Old": plan(7)})
    load = Store.async_load

    async def read(self):
        if self.key == f"{DOMAIN}.{kind}.{entry.entry_id}":
            raise OSError("read failed")
        return await load(self)

    with patch.object(Store, "async_load", read):
        await hass.config_entries.async_reload(entry.entry_id)
        assert entry.state is ConfigEntryState.SETUP_RETRY
    await hass.config_entries.async_reload(entry.entry_id)
    assert _x(entry.runtime_data.room) == [7] and entry.runtime_data.layout_names == ["Old"]
    assert now() == before and _combined(entry) not in hass_storage


async def test_files_written_by_beta_6_are_accepted(hass, hass_storage, hue_box):
    """The fixture was written by 0.6.4b6 itself, from invented rooms."""
    entry, send, _, plan = hue_box
    text = (FIX / "beta6_layouts.json").read_text(encoding="utf-8")
    for i, sid in enumerate(entry.subentries):
        text = text.replace(f"<output {i}>", sid)
    old = json.loads(text)
    before, now = _old_files(hass_storage, entry, old["room"], old["layouts"])
    await hass.config_entries.async_reload(entry.entry_id)
    got = (await send("get"))["result"]
    assert got["room"] == old["room"] and got["layouts"] == [n for n in old["layouts"] if n != "Before first edit"]
    assert (await send("save", room=plan(2)))["success"]
    await hass.config_entries.async_reload(entry.entry_id)
    for name in got["layouts"]:
        opened = (await send("layout", name=name, action="preview"))["result"]["room"]
        assert opened == old["layouts"][name]
        assert (await send("save", room=opened))["success"]
    assert now() == before


@asynccontextmanager
async def _cancelled(owner, name, skip=0, key=None):
    """Cancel the card's command while ``name`` runs, then let ``name`` finish, as a write in another thread would."""
    real, reached, go, calls = getattr(owner, name), asyncio.Event(), asyncio.Event(), 0

    async def paused(self, *args):
        nonlocal calls
        if key is None or self.key == key:
            calls += 1
            if calls == skip + 1:
                reached.set()
                await go.wait()
        return await real(self, *args)

    async def step(self, *args):
        return await asyncio.shield(asyncio.ensure_future(paused(self, *args)))

    with patch.object(owner, name, step):
        yield reached
        command = next(t for t in asyncio.all_tasks() if t.get_name().startswith("websocket_api.async:"))
        command.cancel()
        await asyncio.sleep(0)
        command.cancel()  # once more, while it may be finishing
        await asyncio.sleep(0)
        go.set()
        await asyncio.wait({command}, timeout=5)
        assert command.cancelled()
        await asyncio.sleep(.05)


async def _cancel(job, *where, **options):
    async with _cancelled(*where, **options) as reached:
        waiting = asyncio.ensure_future(job)
        await asyncio.wait_for(reached.wait(), 5)
    waiting.cancel()  # a cancelled command sends no answer
    await asyncio.wait({waiting})


async def _is_settled(hass_storage, entry, send, plan, x):
    """File, lights and announced versions agree, and work goes on without a reload."""
    engine, stored = entry.runtime_data, _state(hass_storage, entry)
    assert engine.room == stored["live"] and _x(engine.room) == x and not engine.trial
    assert (engine.revision, engine.live_revision) == (stored["library_version"], stored["live_version"])
    got = await send("get")
    assert got["success"] and got["result"]["room"] == stored["live"]
    assert (await send("save", room=plan(3)))["success"] and _x(engine.room) == [3]


@pytest.mark.parametrize("step", ["write", "readback"])
@pytest.mark.parametrize("action", ["apply", "keep", "overwrite", "delete"])
async def test_cancelling_never_splits_file_and_lights(hass, hass_storage, room_box, action, step):
    """Home Assistant cancels the card's commands when it stops."""
    from homeassistant.helpers.storage import Store
    entry, send, _, plan = room_box
    await send("save", room=plan(5), as_name="Movie")
    await send("save", room=plan(1))
    if action == "keep":
        trial = (await send("save", room=plan(2), trial=True, trial_mode="rainbow"))["result"]
        job = send("trial", token=trial["token"], keep=True)
    else:
        job = _change(send, plan, action)
    name, skip = {"write": ("_async_write_data", 0), "readback": ("async_load", 1)}[step]
    await _cancel(job, Store, name, skip=skip, key=_combined(entry))
    await _is_settled(hass_storage, entry, send, plan, [2] if action in ("apply", "keep") else [1])


@pytest.mark.parametrize("action", ["apply", "keep", "preset"])
async def test_cancelling_the_very_first_change(hass, hass_storage, room_box, action):
    """Its write is checked, and only the note that the layouts have moved is still missing."""
    from homeassistant.helpers.storage import Store
    entry, send, _, plan = room_box
    marker = f"{DOMAIN}.rooms_moved.{entry.entry_id}"
    if action == "keep":
        trial = (await send("save", room=plan(2), trial=True, trial_mode="rainbow"))["result"]
        job = send("trial", token=trial["token"], keep=True)
    else:
        job = send("save", room=plan(2), **({"as_name": "Movie"} if action == "preset" else {}))
    await _cancel(job, Store, "async_load", skip=1, key=marker)
    await _is_settled(hass_storage, entry, send, plan, [] if action == "preset" else [2])
    assert marker in hass_storage


@pytest.mark.parametrize("command", ["apply", "get"])
async def test_cancelling_a_switch_to_another_area(hass, hass_storage, hue_box, command):
    from custom_components.syncbox_wled.engine import SyncEngine
    entry, send, _, plan = hue_box
    engine = entry.runtime_data
    a, b = engine.presets
    await send("save", room={**plan(1), "area_ref": a})
    change = {**plan(2), "area_ref": b}
    if command == "get":
        await _apply_unconfirmed(entry, send, change)
    await _cancel(send("save", room=change) if command == "apply" else send("get"), SyncEngine, "select_area")
    assert engine.area == b and engine.room == _state(hass_storage, entry)["live"] and _x(engine.room) == [2]
    assert (await send("get"))["success"] and (await send("save", room={**plan(3), "area_ref": b}))["success"]


@pytest.mark.parametrize("pending", ["preset", "apply"])
@pytest.mark.parametrize("change", ["drawing", "area", "version"])
async def test_a_pending_write_only_covers_what_was_asked_for(hass, hass_storage, hue_box, pending, change):
    """The file still carries the write that nobody could check, but its live layout is not the one that was sent."""
    entry, send, _, plan = hue_box
    engine = entry.runtime_data
    a, b = engine.presets
    await send("save", room={**plan(1), "area_ref": a})
    with _unreadable_after_write(entry, 3):
        fields = {"as_name": "Movie"} if pending == "preset" else {}
        assert (await send("save", room={**plan(5), "area_ref": a}, **fields))["error"]["code"] == "unconfirmed"
    before, file = _running(engine), hass_storage[_combined(entry)]
    good = json.dumps(file["data"])
    data = json.loads(good)
    if change == "version":
        data["live_version"] = "other"
        data["live"]["objects"][0]["x"] = 5
    else:
        data["live"]["objects"][0].update(x=9, cells=[9])
    if change == "area":
        data["live"].update(area_ref=b, area_config="cfg-B")
    file["data"] = data
    for reply in [await send("get"), await send("layout", action="preview"), await send("save", room=plan(6))]:
        assert reply["error"]["code"] == "damaged" and "outside" in reply["error"]["message"]
    assert _running(engine) == before and json.dumps(file["data"]) == json.dumps(data)
    # With the expected contents back, the change is finished after all.
    file["data"] = json.loads(good)
    got = (await send("get"))["result"]
    assert engine.area == a and _x(engine.room) == _x(got["room"]) == ([1] if pending == "preset" else [5])
    assert (await send("save", room=plan(6)))["success"]


async def test_a_failed_placement_is_tried_again(room_box):
    from custom_components.syncbox_wled import room
    entry, send, _, plan = room_box
    lamp = entry.runtime_data.outputs[0]
    await send("save", room=plan(1))
    before = lamp.room
    changed = plan(2)
    changed["objects"][0]["cells"] = [9]
    with patch.object(room, "apply_room", side_effect=RuntimeError("placement failed")):
        assert (await send("save", room=changed))["success"]
    assert lamp.room == before
    assert (await send("get"))["success"] and lamp.room != before


async def test_identify_without_sync(hass, hass_ws_client):
    """A light flashes by itself, goes back to what it was doing, and no switch changes."""
    wled = {"data": {"host": "127.0.0.1", "led_count": 10, "mode": "segments", "segments": "0-9 all"},
            "subentry_type": "wled", "title": "Strip", "unique_id": None}
    async with _box(hass, hass_ws_client, LAMP, wled) as (entry, send, _, _plan):
        engine = entry.runtime_data
        lamp, strip = engine.outputs
        engine.enabled = lamp.enabled = False
        calls = []
        hass.states.async_set("light.one", "on", {
            "supported_color_modes": ["color_temp", "xy"], "color_mode": "color_temp", "color_temp_kelvin": 2700,
            "brightness": 72, "rgb_color": (255, 167, 87), "xy_color": (.526, .387)})
        hass.services.async_register("light", "turn_on", lambda c: calls.append(dict(c.data)))
        with patch("custom_components.syncbox_wled.outputs.IDENTIFY_FOR", .05):
            assert (await send("identify", output=lamp.subentry_id))["success"]
            await lamp._flash
        assert calls == [
            {"entity_id": ["light.one"], "rgb_color": [255, 235, 186], "brightness": 255, "transition": 0},
            {"entity_id": ["light.one"], "color_temp_kelvin": 2700, "brightness": 72}]

        frames = []
        strip._send = lambda data: frames.append(bytes(data))
        assert (await send("identify", output=strip.subentry_id, first=2, last=4))["success"]
        await strip._flash
        assert frames[0][:6] == bytes(6) and max(frames[0][6:15]) > 200 and frames[0][15:] == bytes(15)
        assert frames[-1] == bytes(30)
        count = len(frames)
        await asyncio.sleep(.1)
        assert len(frames) == count and not engine.enabled and not lamp.enabled and not engine.trial
        assert (await send("identify", output=strip.subentry_id, section=True, first=5, last=10))["error"]["code"] == "invalid"
        assert (await send("identify", output="gone"))["error"]["code"] == "inactive"


async def test_sync_waits_for_a_flash_to_end(hass, room_box):
    """Otherwise the flash would be what sync restores later."""
    entry, _, _, _ = room_box
    lamp, calls = entry.runtime_data.outputs[0], []
    hass.states.async_set("light.one", "off", {"supported_color_modes": ["rgb"]})
    for service in ("turn_on", "turn_off"):
        hass.services.async_register("light", service, lambda c: calls.append(c.service))
    with patch("custom_components.syncbox_wled.outputs.IDENTIFY_FOR", .05):
        await lamp.flash()
        await asyncio.sleep(0)
        lamp.update([[9, 9, 9]] * 24, 6, 4, 1, True)
        assert not lamp._active
        await lamp._flash
    lamp.update([[9, 9, 9]] * 24, 6, 4, 1, True)
    await hass.async_block_till_done()
    assert calls == ["turn_on", "turn_off", "turn_on"]


@pytest.mark.parametrize("answers", [True, False])
async def test_hue_identify_without_sync_starts_no_stream(hue_box, answers):
    from custom_components.syncbox_wled.hue_output import HueOutput
    entry, send, _, _ = hue_box
    out, puts = entry.runtime_data.outputs[1], []

    class Reply:
        async def __aenter__(self):
            return self

        async def __aexit__(self, *_):
            return False

        def raise_for_status(self):
            if not answers:
                raise TimeoutError

    class Session:
        def put(self, url, **kwargs):
            puts.append((url.rsplit("/", 2)[-2:], kwargs["json"]))
            return Reply()

    out._session = Session()
    out.channel_info = [{"channel": i, "members": [{"service": {"rid": f"ent{i}"}}]} for i in range(3)]
    out._devices = {f"ent{i}": f"dev{i}" for i in range(3)}
    with patch.object(HueOutput, "_start", side_effect=AssertionError("no stream")):
        reply = await send("identify", output=out.subentry_id, channels=[1])
    assert puts == [(["device", "dev1"], {"identify": {"action": "identify"}})]
    assert reply["success"] if answers else reply["error"]["code"] == "inactive"
    assert (await send("identify", output=out.subentry_id, channels=[7]))["error"]["code"] == "inactive" and len(puts) == 1


async def test_twinkly_identify_gives_the_tree_its_mode_back():
    from custom_components.syncbox_wled import twinkly_output as tw
    out = tw.TwinklyOutput("t", "Tree", None, "192.0.2.30")
    modes, frames = ["off"], []

    class Api:
        token = "AAAAAAAAAAA="

        async def gestalt(self):
            return {"number_of_led": 4}

        async def layout(self):
            return None

        async def mode(self):
            return modes[-1]

        async def set_mode(self, mode):
            modes.append(mode)

    out.api, out._send = Api(), frames.append
    with patch.object(tw, "IDENTIFY_FOR", .05):
        await out.flash()
        await out._flash
    assert modes == ["off", "rt", "off"] and frames and len(frames[0]) == 12 and not out.active


GREY = [[90, 90, 90]] * 24


@asynccontextmanager
async def _slow_lamp(hass, hass_ws_client):
    """A lamp that starts off and takes a moment to obey, behind the real scene services."""
    from homeassistant.setup import async_setup_component
    on = {"supported_color_modes": ["rgb"], "color_mode": "rgb"}
    async with _box(hass, hass_ws_client, LAMP) as (entry, send, _, _plan):
        for service in ("create", "turn_on"):
            hass.services.async_remove("scene", service)
        assert await async_setup_component(hass, "scene", {})
        await hass.async_block_till_done()

        async def turn_on(call):
            hass.states.async_set("light.one", "on", {**on, "brightness": call.data.get("brightness", 255),
                                                      "rgb_color": call.data.get("rgb_color", (255, 255, 255))})

        async def turn_off(_call):
            await asyncio.sleep(.09)
            hass.states.async_set("light.one", "off", {"supported_color_modes": ["rgb"]})

        hass.services.async_register("light", "turn_on", turn_on)
        hass.services.async_register("light", "turn_off", turn_off)
        hass.states.async_set("light.one", "off", {"supported_color_modes": ["rgb"]})
        yield entry, send


async def _until(done, seconds=5):
    async with asyncio.timeout(seconds):
        while not done():
            await asyncio.sleep(.01)


def _flashing(lamp):
    return lamp._flash is not None and not lamp._flash.done()


@pytest.mark.parametrize("released", [False, True])
async def test_identify_after_tv_colours_leaves_an_off_lamp_off(hass, hass_ws_client, released):
    """The flash must not remember a TV colour that sync is still taking off the lamp."""
    async with _slow_lamp(hass, hass_ws_client) as (entry, send):
        lamp = entry.runtime_data.outputs[0]
        await entry.runtime_data.stop()
        lamp._closed = False
        lamp.live = False
        lamp.update(GREY, 6, 4, 1, True)
        await _until(lambda: hass.states.get("light.one").attributes.get("brightness") == 90)
        if released:  # sync gives the lamp back by itself, and the tap comes right after
            lamp._last_live -= 6
            lamp.update(GREY, 6, 4, 1, False)
        assert (await send("identify", output=lamp.subentry_id))["success"]
        await _until(lambda: hass.states.get("light.one").attributes.get("brightness") == 255)
        await _until(lambda: not _flashing(lamp))
        await asyncio.sleep(.2)
        assert hass.states.get("light.one").state == "off"


@pytest.mark.parametrize("then", ["tap", "sync"])
async def test_reload_during_a_flash_leaves_an_off_lamp_off(hass, hass_ws_client, then):
    async with _slow_lamp(hass, hass_ws_client) as (entry, send):
        old = entry.runtime_data.outputs[0]
        await send("identify", output=old.subentry_id)
        await _until(lambda: hass.states.get("light.one").state == "on")
        assert await hass.config_entries.async_reload(entry.entry_id)
        assert not _flashing(old) and hass.states.get("light.one").state == "off"
        lamp = entry.runtime_data.outputs[0]
        assert lamp is not old
        if then == "tap":
            await send("identify", output=lamp.subentry_id)
            await _until(lambda: hass.states.get("light.one").state == "on")
            await _until(lambda: not _flashing(lamp))
        else:
            await entry.runtime_data.stop()
            lamp.update(GREY, 6, 4, 1, True)
            await _until(lambda: hass.states.get("light.one").state == "on")
            await lamp.stop()
        await asyncio.sleep(.2)
        assert hass.states.get("light.one").state == "off"


async def test_sync_starting_during_a_flash_still_ends_with_the_lamp_off(hass, hass_ws_client):
    async with _slow_lamp(hass, hass_ws_client) as (entry, send):
        lamp = entry.runtime_data.outputs[0]
        await send("identify", output=lamp.subentry_id)
        await _until(lambda: hass.states.get("light.one").state == "on")
        entry.runtime_data._task.cancel()

        def synced():
            lamp.update(GREY, 6, 4, 1, True)
            return hass.states.get("light.one").attributes.get("brightness") == 90

        await _until(synced)
        assert not _flashing(lamp)
        await lamp.stop()
        await asyncio.sleep(.2)
        assert hass.states.get("light.one").state == "off"


class _Bridge:
    """A Hue bridge that answers after a moment and records what overlaps."""

    def __init__(self, out):
        self.log, self.open, self.overlap = [], 0, False
        self.answers = asyncio.Event()
        self.answers.set()
        out._api, out._session = self.api, self
        out.channel_info = [{"channel": i, "members": [{"service": {"rid": f"ent{i}"}}]} for i in range(3)]
        out._devices = {f"ent{i}": f"dev{i}" for i in range(3)}

    async def _answer(self, what):
        self.overlap = self.overlap or self.open > 0
        self.open += 1
        self.log.append(what)
        await asyncio.sleep(.03)
        await self.answers.wait()
        self.open -= 1

    async def api(self, method, body=None):
        await self._answer((body or {}).get("action", "read"))
        return {"data": [{"channels": [{"channel_id": i, "position": {"x": 0, "y": 0, "z": 0}, "members": []}
                                       for i in range(3)]}]}

    @asynccontextmanager
    async def put(self, url, **_kwargs):
        from unittest.mock import Mock
        await self._answer(url.rsplit("/", 1)[-1])
        yield Mock()


async def test_hue_flashes_each_tapped_lamp_and_never_overlaps_a_stream():
    from unittest.mock import Mock
    from custom_components.syncbox_wled import hue_output
    out = hue_output.HueOutput("h", "Movie", None, "192.0.2.20", "app", "00" * 16, "cfg")
    bridge = _Bridge(out)
    stream = Mock()
    out.active, out._stream = True, Mock()
    await asyncio.gather(out.flash({1}), out.flash({2}))  # both tapped while the bridge is still stopping
    assert bridge.log == ["stop", "dev1", "dev2"] and not bridge.overlap

    bridge.log.clear()
    with patch.object(hue_output, "HueStream", return_value=stream):
        bridge.answers.clear()
        tap = asyncio.create_task(out.flash({0}))
        await _until(lambda: bridge.log)
        for _ in range(3):  # a trial starts before the bridge has answered
            out.update(GREY, 6, 4, 1, True)
            await asyncio.sleep(.001)
        assert not stream.send.called and bridge.log == ["dev0"]
        bridge.answers.set()
        await tap
        async with asyncio.timeout(3):
            while not stream.send.called:
                out.update(GREY, 6, 4, 1, True)
                await asyncio.sleep(.01)
        assert bridge.log == ["dev0", "read", "start"] and not bridge.overlap
        out.live = True
        out.gains = {0: 0, 1: 0}  # a muted lamp can still be found
        out.identify_channels, out.identify_until = {0}, float("inf")
        out._last_send = 0
        out.update(GREY, 6, 4, 1, True)
        frame = stream.send.call_args.args[0]
        assert frame[0] == (255, 235, 186) and frame[1] == (0, 0, 0)
        await out.stop()


def _tree(mode="off"):
    from custom_components.syncbox_wled import twinkly_output as tw
    out = tw.TwinklyOutput("t", "Tree", None, "192.0.2.30")
    modes, frames = [mode], []

    class Api:
        token = "AAAAAAAAAAA="

        async def gestalt(self):
            return {"number_of_led": 4}

        async def layout(self):
            return None

        async def mode(self):
            return modes[-1]

        async def set_mode(self, mode):
            await asyncio.sleep(.02)
            modes.append(mode)
            await asyncio.sleep(.02)

    out.api = Api()
    out._send = lambda data: frames.append((modes[-1], max(data)))
    return out, modes, frames


@pytest.mark.parametrize("after", [.01, .03, .2, "restoring"])
async def test_unloading_twinkly_during_a_flash_gives_its_mode_back(after):
    out, modes, _ = _tree()
    await out.flash()
    if after == "restoring":
        await _until(lambda: out.active)
        await _until(lambda: not out.active)
    else:
        await asyncio.sleep(after)
    await out.stop()
    out.close()
    await asyncio.sleep(.1)
    assert modes[-1] == "off" and not out.active and out._flash.done()
    await out.flash()
    assert out._flash.done()


async def test_twinkly_sync_and_taps_wait_for_the_mode_to_be_given_back():
    out, modes, frames = _tree()
    await out.flash()
    await _until(lambda: out.active)
    await _until(lambda: not out.active)
    out.live = True
    async with asyncio.timeout(3):
        while not out.active or not frames or frames[-1][1] != 90:
            out.update(GREY, 6, 4, 1, True)
            await asyncio.sleep(.005)
    assert modes == ["off", "rt", "off", "rt"] and all(mode == "rt" for mode, _ in frames)
    out.live = False
    await out.stop()
    assert modes[-1] == "off"

    await out.flash()
    await _until(lambda: out.active)
    await _until(lambda: not out.active)
    count = len(frames)
    out.identify_until = asyncio.get_running_loop().time() + .5
    await out.flash()  # tapped again while the mode is being given back
    await _until(lambda: out._flash.done())
    assert len(frames) > count and modes[-1] == "off"


async def test_twinkly_flash_leaves_someone_elses_realtime_mode_alone():
    out, modes, frames = _tree("rt")
    await out.flash()
    await _until(lambda: out._flash.done())
    assert frames and set(modes) == {"rt"} and not out.active


class _LateLamps:
    """Lamps that obey at once, but tell Home Assistant about it a moment later and in order."""

    def __init__(self, hass, late=.12, own_context=True):
        self.hass, self.late, self.own_context = hass, late, own_context
        self.real, self.due = {}, 0
        self.round = lambda data: data
        for service in ("turn_on", "turn_off"):
            hass.services.async_register("light", service, self._obey)

    def _attributes(self, state, brightness, colour):
        base = {"supported_color_modes": ["rgb"]}
        return base if state == "off" else {**base, "color_mode": "rgb", "brightness": brightness, "rgb_color": colour}

    def put(self, entity_id, brightness, colour=(10, 200, 30)):
        """Someone else changes the lamp, and Home Assistant knows at once. None is off."""
        state = "off" if brightness is None else "on"
        self.real[entity_id] = brightness
        self.hass.states.async_set(entity_id, state, self._attributes(state, brightness, colour))

    async def _obey(self, call):
        for entity_id in cv.ensure_list(call.data["entity_id"]):
            on = call.service == "turn_on"
            brightness = call.data.get("brightness", 200) if on else None
            self.real[entity_id] = brightness
            seen = self.round({"brightness": brightness, "colour": tuple(call.data.get("rgb_color", (255, 255, 255)))})
            state = "on" if on else "off"
            self.due += 1
            self.hass.loop.call_later(self.late, self._report, entity_id, state,
                                      self._attributes(state, seen["brightness"], seen["colour"]),
                                      call.context if self.own_context else None)

    def _report(self, entity_id, state, attributes, context):
        self.due -= 1
        self.hass.states.async_set(entity_id, state, attributes, context=context)

    async def settled(self):
        await _until(lambda: not self.due)
        await asyncio.sleep(.02)


@asynccontextmanager
async def _late_box(hass, hass_ws_client, entities=("light.one",), **kwargs):
    from homeassistant.setup import async_setup_component
    lamp = {**LAMP, "data": {**LAMP["data"], "entity_id": list(entities)}}
    async with _box(hass, hass_ws_client, lamp) as (entry, send, _, _plan):
        for service in ("create", "turn_on"):
            hass.services.async_remove("scene", service)
        assert await async_setup_component(hass, "scene", {})
        await hass.async_block_till_done()
        lamps = _LateLamps(hass, **kwargs)
        with patch("custom_components.syncbox_wled.outputs.IDENTIFY_FOR", .25), \
                patch("custom_components.syncbox_wled.room.IDENTIFY_FOR", .25):
            yield entry, send, lamps


async def _tap(entry, send, wait=True):
    lamp = entry.runtime_data.outputs[0]
    assert (await send("identify", output=lamp.subentry_id))["success"]
    if wait:
        await _until(lambda: not _flashing(lamp))


async def _sync(hass, entry, brightness=90):
    """Send TV colours to the lamp, without the engine's own ticks in between."""
    engine = entry.runtime_data
    if engine._task:
        engine._task.cancel()
    lamp = engine.outputs[0]

    def synced():
        lamp.update(GREY, 6, 4, 1, True)
        return hass.states.get(lamp.entity_ids[0]).attributes.get("brightness") == brightness

    await _until(synced)
    return lamp


@pytest.mark.parametrize("own_context", [True, False])
@pytest.mark.parametrize("before", [None, 72])
@pytest.mark.parametrize("then", ["tap", "sync"])
async def test_a_reload_never_remembers_a_flash_the_lamp_still_reports(hass, hass_ws_client, then, before, own_context):
    async with _late_box(hass, hass_ws_client, own_context=own_context) as (entry, send, lamps):
        lamps.put("light.one", before)
        await _tap(entry, send, wait=False)
        await _until(lambda: hass.states.get("light.one").attributes.get("brightness") == 255)
        assert await hass.config_entries.async_reload(entry.entry_id)
        assert lamps.real["light.one"] == before
        assert hass.states.get("light.one").attributes["brightness"] == 255  # the old news
        if then == "tap":
            await _tap(entry, send)
        else:
            await (await _sync(hass, entry)).stop()
        await lamps.settled()
        assert lamps.real["light.one"] == before


@pytest.mark.parametrize("reload", [False, True])
@pytest.mark.parametrize("then", ["tap", "sync"])
@pytest.mark.parametrize(("before", "by_hand"), [(72, None), (None, 72), (72, 255)])
async def test_a_change_by_hand_right_after_a_flash_is_kept(hass, hass_ws_client, before, by_hand, then, reload):
    async with _late_box(hass, hass_ws_client, late=.03) as (entry, send, lamps):
        lamps.put("light.one", before)
        await _tap(entry, send)
        await lamps.settled()
        assert lamps.real["light.one"] == before
        lamps.put("light.one", by_hand, (255, 235, 186))  # even if it looks exactly like the flash
        if reload:
            assert await hass.config_entries.async_reload(entry.entry_id)
        if then == "tap":
            await _tap(entry, send)
        else:
            await (await _sync(hass, entry)).stop()
        await lamps.settled()
        assert lamps.real["light.one"] == by_hand


async def test_a_change_by_hand_after_sync_is_kept(hass, hass_ws_client):
    async with _late_box(hass, hass_ws_client) as (entry, send, lamps):
        lamps.put("light.one", 72)
        await (await _sync(hass, entry)).stop()
        await lamps.settled()
        lamps.put("light.one", None)
        await _tap(entry, send)
        await lamps.settled()
        assert lamps.real["light.one"] is None


async def test_a_flash_returns_to_the_tv_colour_if_sync_may_keep_it(hass, hass_ws_client):
    async with _late_box(hass, hass_ws_client, late=.03) as (entry, send, lamps):
        lamps.put("light.one", None)
        await _tap(entry, send)
        entry.runtime_data.outputs[0].restore = False
        await (await _sync(hass, entry)).stop()
        await lamps.settled()
        assert lamps.real["light.one"] == 90
        await _tap(entry, send)
        await lamps.settled()
        assert lamps.real["light.one"] == 90


@pytest.mark.parametrize("before", [None, 72])
async def test_a_lamp_is_put_back_before_it_has_reported_anything(hass, hass_ws_client, before):
    """Home Assistant still shows the old state, but that doesn't mean that the lamp is in it."""
    async with _late_box(hass, hass_ws_client, late=.5) as (entry, send, lamps):
        lamps.put("light.one", before)
        await _tap(entry, send)
        await lamps.settled()
        assert lamps.real["light.one"] == before


async def test_fading_and_rounded_reports_are_not_a_change_by_hand(hass, hass_ws_client):
    async with _late_box(hass, hass_ws_client) as (entry, send, lamps):
        lamps.put("light.one", None)
        lamps.round = lambda seen: {"brightness": seen["brightness"] and seen["brightness"] - 40, "colour": (255, 200, 90)}
        for _ in range(3):
            await _tap(entry, send)
        await (await _sync(hass, entry, 50)).stop()
        await _tap(entry, send)
        await lamps.settled()
        assert lamps.real["light.one"] is None


@pytest.mark.parametrize("grouped", [False, True])
async def test_lamps_that_report_at_different_times(hass, hass_ws_client, grouped):
    """One lamp still reports the flash, the other has been changed by hand since."""
    lights = ["light.one", "light.two"]
    async with _late_box(hass, hass_ws_client, ["light.room"] if grouped else lights) as (entry, send, lamps):
        lamps.put("light.one", None)
        lamps.put("light.two", 72)
        if grouped:
            hass.states.async_set("light.room", "on", {"entity_id": lights, "supported_color_modes": ["rgb"],
                                                       "color_mode": "rgb", "brightness": 72, "rgb_color": (1, 2, 3)})
            obey = lamps._obey

            async def turn(call):
                ids = [e for i in cv.ensure_list(call.data["entity_id"]) for e in (lights if i == "light.room" else [i])]
                await obey(type(call)(hass, call.domain, call.service, {**call.data, "entity_id": ids}, call.context))
            for service in ("turn_on", "turn_off"):
                hass.services.async_register("light", service, turn)
        await _tap(entry, send)
        assert lamps.real == {"light.one": None, "light.two": 72}
        assert hass.states.get("light.one").state == "on"
        lamps.put("light.two", 33)
        await _tap(entry, send)
        await lamps.settled()
        assert lamps.real == {"light.one": None, "light.two": 33}


@pytest.mark.parametrize("grouped", [False, True])
@pytest.mark.parametrize("before", [None, (30, 150)])
async def test_real_light_entities_that_fade_and_report_late(hass, hass_ws_client, before, grouped):
    """The real light platform and light group, with lamps that report halfway through a fade."""
    from homeassistant.components.light import ColorMode, LightEntity
    from homeassistant.setup import async_setup_component
    from pytest_homeassistant_custom_component.common import setup_test_component_platform

    class Lamp(LightEntity):
        _attr_should_poll = False
        _attr_supported_color_modes = {ColorMode.HS}
        _attr_color_mode = ColorMode.HS

        def __init__(self, name, brightness):
            self._attr_name = self._attr_unique_id = name
            self.real = brightness
            self._attr_is_on, self._attr_brightness, self._attr_hs_color = brightness is not None, brightness, (120, 50)

        def _later(self, delay, on, brightness, hs):
            def report():
                self._attr_is_on, self._attr_brightness, self._attr_hs_color = on, brightness, hs
                self.async_write_ha_state()
            self.hass.loop.call_later(delay, report)

        async def async_turn_on(self, **kwargs):
            old, self.real = self.real or 0, kwargs.get("brightness", 255)
            hs = kwargs.get("hs_color", self._attr_hs_color)
            self._later(.06, True, (old + self.real) // 2 or 1, hs)
            self._later(.12, True, self.real, hs)

        async def async_turn_off(self, **kwargs):
            self.real = None
            self._later(.12, False, None, self._attr_hs_color)

    lamps = [Lamp("one", before and before[0]), Lamp("two", before and before[1])]
    setup_test_component_platform(hass, "light", lamps)
    ids = ["light.one", "light.two"]
    groups = [{"platform": "group", "name": "room", "entities": ids}] if grouped else []
    assert await async_setup_component(hass, "light", {"light": [{"platform": "test"}, *groups]})
    await hass.async_block_till_done()
    from custom_components.syncbox_wled.outputs import LightOutput

    def output():
        return LightOutput(hass, "sub", "Room", ["light.room"] if grouped else ids, "all", 10, .5, True)

    def real():
        return tuple(lamp.real for lamp in lamps)

    expected = before or (None, None)
    with patch("custom_components.syncbox_wled.outputs.IDENTIFY_FOR", .1):
        for wait in (0, .03, .07, .13):  # each time the lamps have got a bit further with their reports
            out = output()
            await out.flash()
            await _until(lambda: not _flashing(out))
            assert real() == expected
            await asyncio.sleep(wait)
            out = output()  # as after a reload
            for _ in range(15):
                out.update(GREY, 6, 4, 1, True)
                await asyncio.sleep(.01)
            assert real() == (90, 90)
            await out.stop()
            assert real() == expected
            await asyncio.sleep(wait)
        await asyncio.sleep(.2)
        assert [hass.states.get(e).attributes.get("brightness") for e in ids] == list(expected)
        await hass.services.async_call("light", "turn_on", {"entity_id": "light.one", "brightness": 200}, blocking=True)
        await asyncio.sleep(.15)
        await out.flash()
        await _until(lambda: not _flashing(out))
        assert real() == (200, expected[1])
        await asyncio.sleep(.2)


async def test_a_light_that_answers_too_late_does_not_stay_on(hass, hass_ws_client):
    async with _late_box(hass, hass_ws_client) as (entry, send, lamps):
        lamps.put("light.one", None)
        obey = lamps._obey

        async def slow(call):
            await asyncio.sleep(.3)
            await obey(call)

        hass.services.async_register("light", "turn_on", slow)
        with patch("custom_components.syncbox_wled.outputs.SERVICE_WAIT", .1):
            await _tap(entry, send, wait=False)
            await asyncio.sleep(.02)
            await entry.runtime_data.outputs[0].stop()
            await asyncio.sleep(.4)
        await lamps.settled()
        assert lamps.real["light.one"] is None


async def test_no_flash_for_a_lamp_whose_state_is_unknown(hass, hass_ws_client):
    async with _late_box(hass, hass_ws_client) as (entry, send, lamps):
        hass.states.async_set("light.one", "unavailable", {})
        async with asyncio.timeout(.2):  # and it doesn't keep trying
            await _tap(entry, send)
        assert not lamps.real


@pytest.mark.parametrize("ending", ["stop", "unload", "sync off"])
async def test_twinkly_never_starts_after_it_was_stopped(ending):
    out, modes, frames = _tree()
    out.update(GREY, 6, 4, 1, True)  # the start is planned but hasn't had its turn
    if ending == "sync off":
        out.update(GREY, 6, 4, 1, False)
    else:
        await out.stop()
    if ending == "unload":
        out.close()
    await asyncio.sleep(.15)
    assert modes == ["off"] and not out.active and not frames
    if ending != "unload":
        out.update(GREY, 6, 4, 1, True)
        await _until(lambda: out.active)


async def test_an_unreachable_twinkly_is_tried_once_per_tap():
    from custom_components.syncbox_wled.twinkly_output import TwinklyError
    out, _, _ = _tree()
    tries = []

    async def gestalt():
        tries.append(1)
        await asyncio.sleep(.02)
        raise TwinklyError("offline")

    out.api.gestalt = gestalt
    for _ in range(2):  # the second tap falls in the pause after a failed start
        out.identify_until = asyncio.get_running_loop().time() + .4
        await out.flash()
        await asyncio.sleep(.2)
        assert len(tries) == 1 and not _flashing(out)
