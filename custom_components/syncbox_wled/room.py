"""Room placements: storage, applying them to outputs, and the websocket API used by the room card."""
from __future__ import annotations

import logging
from datetime import timedelta
from pathlib import Path
from typing import Any

import voluptuous as vol

from homeassistant.components import websocket_api
from homeassistant.components.http import StaticPathConfig
from types import MappingProxyType

from homeassistant.config_entries import ConfigEntryState, ConfigSubentry
from homeassistant.core import HomeAssistant, callback
from homeassistant.helpers.event import async_track_time_interval
from homeassistant.helpers.storage import Store

from .const import (
    CONF_ENTITIES, CONF_HOST, CONF_LED_COUNT, CONF_MODE, CONF_RATE, CONF_REGION, CONF_RESTORE, CONF_SEGMENTS,
    CONF_TRANSITION, DOMAIN, SUB_HUE, SUB_LIGHT, SUB_TWINKLY, SUB_WLED,
)

_LOGGER = logging.getLogger(__name__)

CARD_URL = f"/{DOMAIN}/syncbox-room-card.js"
DEFAULT_ROOM = {"width": 5.0, "depth": 4.0, "height": 2.5, "objects": []}
LIVE_INTERVAL = 0.1  # s between live colour pushes to the card


def _store(hass: HomeAssistant, entry_id: str) -> Store:
    return Store(hass, 1, f"{DOMAIN}.room.{entry_id}")


async def async_load_room(hass: HomeAssistant, entry_id: str) -> dict:
    return await _store(hass, entry_id).async_load() or dict(DEFAULT_ROOM)


def apply_room(engine, room: dict) -> None:  # noqa: ANN001
    """Point every output at its room placement (or back at its configured mapping)."""
    from .hue_output import HueOutput
    from .outputs import LightOutput, WledOutput
    from .roommap import RoomRenderer, objects_for, path_leds, path_points, to_uv

    has_layout = bool(room and room.get("objects"))
    for out in engine.outputs:
        objs = objects_for(room, out.subentry_id)
        out.idle = has_layout and not objs  # with a room layout, only placed outputs run
        if isinstance(out, WledOutput):
            leds = [led for o in objs if o.get("kind") == "path" and len(o.get("points", [])) >= 2
                    for led in path_leds(path_points(o), room)]
            out.room = RoomRenderer(leds, out.led_count) if leds else None
        elif isinstance(out, HueOutput):
            uv = {int(o["channel"]): to_uv(o, room) for o in objs if o.get("kind") == "point" and o.get("channel") is not None}
            out.room = uv or None
        elif isinstance(out, LightOutput):
            pts = [o for o in objs if o.get("kind") == "point"]
            out.room = to_uv(pts[0], room) if pts else None
        elif getattr(out, "coords", None) is not None:  # Twinkly: keep the placement, LEDs are mapped from it
            pts = [o for o in objs if o.get("kind") == "point"]
            out.room = (pts[0], room) if pts else None


# --------------------------------------------------------------------------- setup (once per HA)
async def async_setup_room_api(hass: HomeAssistant) -> None:
    if hass.data.get(f"{DOMAIN}_room_api"):
        return
    hass.data[f"{DOMAIN}_room_api"] = True
    await hass.http.async_register_static_paths(
        [StaticPathConfig(CARD_URL, str(Path(__file__).parent / "frontend" / "syncbox-room-card.js"), False)])
    if "frontend" in hass.config.components:
        from homeassistant.components.frontend import add_extra_js_url
        add_extra_js_url(hass, CARD_URL)
    websocket_api.async_register_command(hass, ws_get)
    websocket_api.async_register_command(hass, ws_save)
    websocket_api.async_register_command(hass, ws_live)
    websocket_api.async_register_command(hass, ws_add_output)


def _entry(hass: HomeAssistant, entry_id: str | None):  # noqa: ANN202
    entries = [e for e in hass.config_entries.async_entries(DOMAIN) if e.state is ConfigEntryState.LOADED]
    if entry_id:
        entries = [e for e in entries if e.entry_id == entry_id]
    return entries[0] if entries else None


async def _describe_outputs(hass: HomeAssistant, entry, room: dict) -> list[dict]:  # noqa: ANN001
    from . import layout_from
    from .roommap import loop_object

    w, d, h = room["width"], room["depth"], room["height"]
    outs: list[dict] = []
    for sid, sub in entry.subentries.items():
        out = entry.runtime_data.output(sid)
        if out is None:
            continue
        item: dict[str, Any] = {"id": sid, "type": sub.subentry_type, "title": sub.title}
        if sub.subentry_type == SUB_WLED:
            n = int(sub.data[CONF_LED_COUNT])
            item["led_count"] = n
            if sub.data.get(CONF_MODE, "loop") == "loop":
                item["suggest"] = [loop_object(layout_from(sub.data), room)]
            else:
                item["suggest"] = [{"kind": "path", "points": [{"x": 0.0, "y": 0.0, "z": h, "led": 0},
                                                               {"x": w, "y": 0.0, "z": h, "led": n - 1}]}]
        elif sub.subentry_type == SUB_HUE:
            chans = out.channel_info or await out.fetch_channels()
            item["channels"] = chans
            item["suggest"] = [{"kind": "point", "channel": c["channel"],
                                "x": round((c["position"]["x"] + 1) / 2 * w, 2),
                                "y": round((1 - c["position"]["y"]) / 2 * d, 2),
                                "z": round((c["position"]["z"] + 1) / 2 * h, 2)} for c in chans]
        elif sub.subentry_type == SUB_LIGHT:
            item["entities"] = list(sub.data.get(CONF_ENTITIES, []))
            item["suggest"] = [{"kind": "point", "channel": None, "x": w / 2, "y": d / 2, "z": 1.0}]
        elif sub.subentry_type == SUB_TWINKLY:
            item["led_count"] = out.led_count or None
            item["suggest"] = [{"kind": "point", "channel": None, "x": round(w * 0.15, 2), "y": round(d * 0.15, 2), "z": 0.0}]
        outs.append(item)
    return outs


@websocket_api.websocket_command({vol.Required("type"): f"{DOMAIN}/room/get", vol.Optional("entry_id"): str})
@websocket_api.async_response
async def ws_get(hass: HomeAssistant, connection, msg: dict) -> None:  # noqa: ANN001
    entry = _entry(hass, msg.get("entry_id"))
    if entry is None:
        connection.send_error(msg["id"], "not_found", "No loaded Sync Box entry")
        return
    room = await async_load_room(hass, entry.entry_id)
    connection.send_result(msg["id"], {"entry_id": entry.entry_id, "title": entry.title, "room": room,
                                       "outputs": await _describe_outputs(hass, entry, room),
                                       "candidates": _candidates(hass, entry)})


COLOUR_MODES = {"hs", "xy", "rgb", "rgbw", "rgbww"}


def _candidates(hass: HomeAssistant, entry) -> dict:  # noqa: ANN001
    """Every WLED controller and every colour light in Home Assistant (any area) not already driven by this sync box."""
    from homeassistant.helpers import area_registry as ar, device_registry as dr, entity_registry as er

    used_hosts = {s.data.get(CONF_HOST) for s in entry.subentries.values() if s.subentry_type in (SUB_WLED, SUB_TWINKLY)}
    used_lights = {e for s in entry.subentries.values() if s.subentry_type == SUB_LIGHT for e in s.data.get(CONF_ENTITIES, [])}
    wled = [{"host": e.data["host"], "title": e.title} for e in hass.config_entries.async_entries("wled")
            if e.data.get("host") and e.data["host"] not in used_hosts]
    twinkly = [{"host": e.data["host"], "title": e.title} for e in hass.config_entries.async_entries("twinkly")
               if e.data.get("host") and e.data["host"] not in used_hosts]
    ents, devs, areas = er.async_get(hass), dr.async_get(hass), ar.async_get(hass)
    lights = []
    for st in hass.states.async_all("light"):
        modes = set(st.attributes.get("supported_color_modes") or [])
        if st.entity_id in used_lights or not modes & COLOUR_MODES:
            continue  # colour lights only
        area_id = None
        if (ent := ents.async_get(st.entity_id)) is not None:
            area_id = ent.area_id or (devs.async_get(ent.device_id).area_id if ent.device_id and devs.async_get(ent.device_id) else None)
        area = areas.async_get_area(area_id).name if area_id and areas.async_get_area(area_id) else ""
        lights.append({"entity_id": st.entity_id, "name": st.name, "area": area})
    lights.sort(key=lambda x: (x["area"].lower() or "~", x["name"].lower()))
    return {"wled": wled, "twinkly": twinkly, "lights": lights}


@websocket_api.websocket_command({
    vol.Required("type"): f"{DOMAIN}/room/add_output", vol.Optional("entry_id"): str,
    vol.Required("kind"): vol.In([SUB_WLED, SUB_TWINKLY, SUB_LIGHT]),
    vol.Optional("host"): str, vol.Optional("entity_id"): [str],
})
@websocket_api.require_admin
@websocket_api.async_response
async def ws_add_output(hass: HomeAssistant, connection, msg: dict) -> None:  # noqa: ANN001
    """Create a WLED or colour-light output from the card (same as Add output on the integration page)."""
    from .config_flow import _wled_info

    entry = _entry(hass, msg.get("entry_id"))
    if entry is None:
        connection.send_error(msg["id"], "not_found", "No loaded Sync Box entry")
        return
    if msg["kind"] == SUB_WLED:
        host = (msg.get("host") or "").strip()
        info = await _wled_info(hass, host) if host else None
        if not info:
            connection.send_error(msg["id"], "cannot_connect", f"No WLED answering at {host}")
            return
        n = int(info.get("leds", {}).get("count", 0))
        sub = ConfigSubentry(data=MappingProxyType({CONF_HOST: host, CONF_LED_COUNT: n, CONF_MODE: "segments",
                                                    CONF_SEGMENTS: f"0-{max(0, n - 1)} all"}),
                             subentry_type=SUB_WLED, title=info.get("name", host), unique_id=None)
    elif msg["kind"] == SUB_TWINKLY:
        from .config_flow import _twinkly_info

        host = (msg.get("host") or "").strip()
        info = await _twinkly_info(hass, host) if host else None
        if not info:
            connection.send_error(msg["id"], "cannot_connect", f"No Twinkly answering at {host}")
            return
        sub = ConfigSubentry(data=MappingProxyType({CONF_HOST: host, "tree_mapping": "screen", "mirror": False,
                                                    "tree_height": 2.3}),
                             subentry_type=SUB_TWINKLY, title=info.get("device_name") or host, unique_id=None)
    else:
        ids = [e for e in msg.get("entity_id") or [] if hass.states.get(e)]
        if not ids:
            connection.send_error(msg["id"], "invalid", "Pick at least one light")
            return
        title = ", ".join(hass.states.get(e).name for e in ids)
        sub = ConfigSubentry(data=MappingProxyType({CONF_ENTITIES: ids, CONF_REGION: "all", CONF_RATE: 2.0,
                                                    CONF_TRANSITION: 0.5, CONF_RESTORE: True}),
                             subentry_type=SUB_LIGHT, title=title, unique_id=None)
    hass.config_entries.async_add_subentry(entry, sub)  # the entry reloads with the new output
    connection.send_result(msg["id"], {"output": sub.subentry_id, "title": sub.title})


_POINT = vol.Schema({vol.Required("x"): vol.Coerce(float), vol.Required("y"): vol.Coerce(float),
                     vol.Required("z"): vol.Coerce(float), vol.Optional("led"): vol.Coerce(int)}, extra=vol.ALLOW_EXTRA)
_OBJECT = vol.Schema({
    vol.Required("id"): str, vol.Required("output"): str, vol.Required("kind"): vol.In(["point", "path"]),
    vol.Optional("channel"): vol.Any(None, vol.Coerce(int)),
    vol.Optional("x"): vol.Coerce(float), vol.Optional("y"): vol.Coerce(float), vol.Optional("z"): vol.Coerce(float),
    vol.Optional("points"): [_POINT], vol.Optional("label"): str,
    vol.Optional("closed"): bool, vol.Optional("close_led"): vol.Any(None, vol.Coerce(int)),
}, extra=vol.ALLOW_EXTRA)
_ROOM = vol.Schema({
    vol.Required("width"): vol.All(vol.Coerce(float), vol.Range(min=0.5, max=50)),
    vol.Required("depth"): vol.All(vol.Coerce(float), vol.Range(min=0.5, max=50)),
    vol.Required("height"): vol.All(vol.Coerce(float), vol.Range(min=1, max=10)),
    vol.Required("objects"): [_OBJECT],
    vol.Optional("tv"): vol.Schema({vol.Optional("x"): vol.Coerce(float), vol.Optional("y"): vol.Coerce(float),
                                    vol.Optional("angle"): vol.Coerce(float),
                                    vol.Optional("wall"): vol.In(["front", "right", "back", "left"]),
                                    vol.Optional("pos"): vol.Coerce(float),
                                    vol.Required("width"): vol.All(vol.Coerce(float), vol.Range(min=0.1))}),
}, extra=vol.ALLOW_EXTRA)


@websocket_api.websocket_command({vol.Required("type"): f"{DOMAIN}/room/save", vol.Optional("entry_id"): str,
                                  vol.Required("room"): dict})
@websocket_api.require_admin
@websocket_api.async_response
async def ws_save(hass: HomeAssistant, connection, msg: dict) -> None:  # noqa: ANN001
    entry = _entry(hass, msg.get("entry_id"))
    if entry is None:
        connection.send_error(msg["id"], "not_found", "No loaded Sync Box entry")
        return
    try:
        room = _ROOM(msg["room"])
    except vol.Invalid as err:
        connection.send_error(msg["id"], "invalid", str(err))
        return
    for o in room["objects"]:
        if o["kind"] == "path" and len(o.get("points", [])) < 2:
            connection.send_error(msg["id"], "invalid", "a strip needs at least 2 points")
            return
    await _store(hass, entry.entry_id).async_save(room)
    entry.runtime_data.room = room
    apply_room(entry.runtime_data, room)
    connection.send_result(msg["id"], {"saved": True})


@websocket_api.websocket_command({vol.Required("type"): f"{DOMAIN}/room/live", vol.Optional("entry_id"): str})
@callback
def ws_live(hass: HomeAssistant, connection, msg: dict) -> None:  # noqa: ANN001
    """Push the smoothed screen zones ~10x a second while the card is open."""
    entry = _entry(hass, msg.get("entry_id"))
    if entry is None:
        connection.send_error(msg["id"], "not_found", "No loaded Sync Box entry")
        return
    engine = entry.runtime_data

    @callback
    def push(_now) -> None:  # noqa: ANN001
        f, cur = engine.frame, engine.zones
        connection.send_message(websocket_api.event_message(msg["id"], {
            "streaming": engine.streaming,
            "cols": f.cols if f else 6, "rows": f.rows if f else 4,
            "zones": [[int(c) for c in z] for z in cur] if (cur and engine.streaming) else None,
        }))

    connection.subscriptions[msg["id"]] = async_track_time_interval(
        hass, push, timedelta(seconds=LIVE_INTERVAL))
    connection.send_result(msg["id"])
