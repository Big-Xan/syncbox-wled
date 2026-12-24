"""Room placements: storage, applying them to outputs, and the websocket API used by the room card."""
from __future__ import annotations

import asyncio
import functools
import logging
import time
from contextlib import contextmanager
from uuid import uuid4
from datetime import timedelta
from pathlib import Path
from typing import Any

import aiohttp
import voluptuous as vol

from homeassistant.components import websocket_api
from homeassistant.components.http import StaticPathConfig
from types import MappingProxyType

from homeassistant.config_entries import ConfigEntryState, ConfigSubentry
from homeassistant.core import HomeAssistant, callback
from homeassistant.helpers import entity_registry as er
from homeassistant.helpers.event import async_track_time_interval

from .discovery import wled_names
from .hue_stream import HueStreamError
from .layout_store import (
    BACKUP_TITLES, PREVIOUS_TITLE, LayoutDamagedError, LayoutStoreError, async_load_state, async_save_state, describe,
    is_pending, new_version, replace_live, same_plan, settled,
)
from .outputs import IDENTIFY_FOR
from .regions import LayoutError, parse_segments, region_cells
from .roommap import segment_plan, strip_sources, validate_plan, ring_source
from .const import (
    CONF_ENTITIES, CONF_HOST, CONF_LED_COUNT, CONF_MODE, CONF_RATE, CONF_REGION, CONF_RESTORE, CONF_SEGMENTS,
    CONF_TRANSITION, DOMAIN, SUB_HUE, SUB_LIGHT, SUB_TWINKLY, SUB_WLED,
)

_LOGGER = logging.getLogger(__name__)

CARD_URL = f"/{DOMAIN}/syncbox-room-card.js"
LIVE_INTERVAL = 0.1  # s between live colour pushes to the card


_RESERVED = {title.casefold() for title in (*BACKUP_TITLES.values(), PREVIOUS_TITLE)}  # for new presets only
_VERSION = vol.Any(str, int)  # cards before 0.6.4b9 sent numbers, which never match
_OUTDATED = ("outdated", "This card is older than the integration. Reload the page, then try again.")


_TAGS = vol.All([vol.All(str, vol.Length(min=1, max=18))], vol.Length(max=5), vol.Unique())


def _layout_lock(hass, entry_id: str) -> asyncio.Lock:
    return hass.data.setdefault((DOMAIN, "layouts", entry_id), asyncio.Lock())


def _tells_outcome(handler):
    """Give every storage problem its own code, so the card knows what is certain and what is not."""
    @functools.wraps(handler)
    async def handle(hass, connection, msg):
        try:
            await handler(hass, connection, msg)
        except LayoutStoreError as err:
            connection.send_error(msg["id"], err.code, str(err))
    return handle


@contextmanager
def _already_stored(step: str):
    """A change that is stored has been made. Trouble in what follows is logged, never reported as a failed change."""
    try:
        yield
    except Exception:  # noqa: BLE001
        _LOGGER.exception("The layout is stored, but %s failed", step)


async def _finish(hass, work):
    """Let ``work`` finish even if the caller is cancelled, then pass that on. Called with the entry lock, which stays held.

    A write can't be called back once its thread runs. So a change always reaches its end, and is never left stored
    without the lights following it.
    """
    task, cancelled = hass.async_create_task(work), False
    while not task.done():
        try:
            await asyncio.wait({task})
        except asyncio.CancelledError:
            cancelled = True
    if cancelled:
        if not task.cancelled() and (err := task.exception()):
            _LOGGER.warning("A layout change was cancelled, and failed: %s", err)
        raise asyncio.CancelledError
    return task.result()


def _place(engine) -> None:
    """Put the stored room on the lights. If that fails, the next read tries again."""
    engine.misplaced = True
    with _already_stored("placing the lights"):
        apply_room(engine, engine.room)
        engine.misplaced = False


async def _run_stored(engine, state: dict) -> None:
    """Called with the entry lock, once ``state`` is known to be stored and its area was checked."""
    live = state["live"]
    if sid := live.get("area_ref"):
        with _already_stored("switching the Hue area"):
            await engine.select_area(sid)
    engine.room = live
    _place(engine)
    show_state(engine, state)
    with _already_stored("telling the entities"):
        engine._on_status()


async def load_and_settle(hass, entry) -> dict:
    """Called with the entry lock. Read what is stored, which must be what the lights use.

    The one difference that is resolved here is a change of our own that was written but could not be checked, and
    still is what we sent: it is finished now, as a restart would do. Any other difference came from outside. Reading
    must not act on that, so it is refused, and the lights and the announced versions stay as they are.
    """
    engine = entry.runtime_data
    state = await async_load_state(hass, entry.entry_id)
    live, running = state["live"], engine.trial["previous"] if engine.trial else engine.room
    if live != running:
        # A trial can only start on a settled layout, so all that can differ during one is a preset's name.
        if not is_pending(hass, entry.entry_id, state) or (engine.trial and not same_plan(live, running)):
            raise LayoutDamagedError("The layout file was changed outside this integration. Your lights keep their current "
                                     "layout. To use the file, reload this box under Settings > Devices & services.")
        if engine.trial:
            engine.trial["previous"] = live
        else:
            try:
                bind_area(engine, dict(live))  # as strict as applying it now, and nothing has changed yet
            except ValueError as err:
                raise LayoutDamagedError("Your last change was saved, but its Hue area has changed since. Your lights keep their "
                                         "current layout. Reload this box under Settings > Devices & services.") from err
            await _finish(hass, _run_stored(engine, state))
    elif engine.misplaced and not engine.trial:
        _place(engine)
    settled(hass, entry.entry_id)
    show_state(engine, state)
    return state


async def async_load_room(hass: HomeAssistant, entry_id: str) -> dict:
    return (await async_load_state(hass, entry_id))["live"]


def apply_room(engine, room: dict) -> None:  # noqa: ANN001
    """Point every output at its room placement (or back at its configured mapping)."""
    from .hue_output import HueOutput
    from .outputs import LightOutput, WledOutput
    from .roommap import RoomRenderer, objects_for, path_leds, path_points, source_for

    has_layout = bool(room and room.get("objects"))
    for out in engine.outputs:
        objs = objects_for(room, out.subentry_id)
        out.idle = has_layout and not objs and room.get("pause_unplaced", True)
        out.placed = bool(objs)
        # Baseline remains in the subentry. Only an explicit local override
        # changes sampling. Missing mode means a pre-beta-2 spatial layout.
        if isinstance(out, HueOutput):
            objs = [o for o in objs if o.get("area", out.config_id) == out.config_id]
            out.gains, out.expected, out.expected_strips = {}, {}, {}
            for obj in objs:
                for ch in obj.get("channels") or [obj.get("channel")]:
                    out.gains[ch] = obj.get("gain", 100)
                    if obj.get("service"):
                        out.expected_strips[ch] = (obj["service"], obj["channels"])
                    if obj.get("member"):
                        out.expected[ch] = obj["member"]
        objs = [o for o in objs if o.get("mapping") != "configured"]
        if isinstance(out, WledOutput):
            leds = []
            for obj in objs:
                if obj.get("mapping") == "advanced":
                    try:
                        sources = strip_sources(obj, room, out.led_count)
                    except LayoutError:
                        continue  # controller resized, fall back to the configured mapper
                    leds.extend((i, source, None) for i, source in sources.items())
                elif obj.get("kind") == "path":
                    cells = obj.get("cells") if obj.get("mapping") == "zones" else None
                    if cells and (ring := obj.get("ring")):
                        ids = [p["led"] for p in path_points(obj)]
                        first, last = min(ids), max(ids)
                        leds.extend((i, ring_source(cells, i-first, last-first+1, ring), None)
                                    for i in range(first, min(last+1, out.led_count)))
                    else:
                        leds.extend(path_leds(path_points(obj), room, cells))
            fallback = out.mapper if room.get("preserve_segments", False) or any(
                obj.get("mapping") in ("zones", "advanced") for obj in objs) else None
            out.room = RoomRenderer(leds, out.led_count, fallback) if leds else None
        elif isinstance(out, HueOutput):
            out.strips = {}
            for obj in objs:
                if obj.get("service") and (channels := obj.get("channels")):
                    sources = strip_sources(obj, room, len(channels))
                    for i, ch in enumerate(channels):
                        if i in sources:
                            out.strips[ch] = (obj["service"], channels, sources[i])
            uv = {int(o["channel"]): source_for(o, room) for o in objs
                  if o.get("kind") == "point" and o.get("channel") is not None}
            out.room = uv or None
        elif isinstance(out, LightOutput):
            pts = [o for o in objs if o.get("kind") == "point"]
            out.room = source_for(pts[0], room) if pts else None
        elif getattr(out, "coords", None) is not None:  # Twinkly: keep the placement, LEDs are mapped from it
            pts = [o for o in objs if o.get("kind") == "point"]
            out.room = (pts[0], room) if pts else None


# --------------------------------------------------------------------------- setup (once per HA)
async def _register_card(hass: HomeAssistant) -> None:
    """Use Lovelace storage when available, with the frontend loader as fallback."""
    from homeassistant.components.frontend import add_extra_js_url

    lovelace = hass.data.get("lovelace")
    resources = (lovelace.get("resources") if isinstance(lovelace, dict)
                 else getattr(lovelace, "resources", None))
    url = f"{CARD_URL}?v=0.6.4b17"
    try:
        if resources is not None:
            if hasattr(resources, "async_get_info"):
                await resources.async_get_info()
            for item in resources.async_items():
                if item["url"].split("?")[0] == CARD_URL:
                    if hasattr(resources, "async_update_item") and item["url"] != url:
                        await resources.async_update_item(item["id"], {"url": url, "res_type": "module"})
                    return
            if hasattr(resources, "async_create_item"):
                await resources.async_create_item({"res_type": "module", "url": url})
                return
    except Exception:
        _LOGGER.warning("Unable to register room card resource, using frontend loader", exc_info=True)
    add_extra_js_url(hass, url)


async def async_setup_room_api(hass: HomeAssistant) -> None:
    if hass.data.get(f"{DOMAIN}_room_api"):
        return
    hass.data[f"{DOMAIN}_room_api"] = True
    assets = Path(__file__).parent / "frontend"
    await hass.http.async_register_static_paths([
        StaticPathConfig(CARD_URL, str(assets / "syncbox-room-card.js"), False),
        StaticPathConfig(f"/{DOMAIN}/segments.svg", str(assets / "segments.svg"), False),
    ])
    if "frontend" in hass.config.components:
        await _register_card(hass)
    websocket_api.async_register_command(hass, ws_segments)
    websocket_api.async_register_command(hass, ws_boxes)
    websocket_api.async_register_command(hass, ws_get)
    websocket_api.async_register_command(hass, ws_save)
    websocket_api.async_register_command(hass, ws_trial)
    websocket_api.async_register_command(hass, ws_identify)
    websocket_api.async_register_command(hass, ws_layout)
    websocket_api.async_register_command(hass, ws_live)
    websocket_api.async_register_command(hass, ws_add_output)


@websocket_api.websocket_command({vol.Required("type"): f"{DOMAIN}/boxes"})
@callback
def ws_boxes(hass: HomeAssistant, connection, msg: dict) -> None:
    connection.send_result(msg["id"], boxes(hass))


def boxes(hass):
    return [
        {"id": e.entry_id, "name": e.title, "ip": e.runtime_data.sources.box_ip}
        for e in hass.config_entries.async_entries(DOMAIN) if e.state is ConfigEntryState.LOADED
    ]


def _entry(hass: HomeAssistant, entry_id: str | None):  # noqa: ANN202
    entries = [e for e in hass.config_entries.async_entries(DOMAIN) if e.state is ConfigEntryState.LOADED]
    if entry_id:
        entries = [e for e in entries if e.entry_id == entry_id]
    return entries[0] if entries else None


async def _describe_outputs(hass: HomeAssistant, entry, room: dict) -> list[dict]:  # noqa: ANN001
    from . import layout_from
    from .roommap import loop_object
    from .hue_output import channel_zone, strip_groups, member_key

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
            if sub.data.get(CONF_MODE) == "segments":
                item["segments"] = sub.data.get(CONF_SEGMENTS, "")
            if sub.data.get(CONF_MODE, "loop") == "loop":
                item["suggest"] = [loop_object(layout_from(sub.data), room)]
            else:
                item["suggest"] = [{"kind": "path", "points": [{"x": 0.0, "y": 0.0, "z": h, "led": 0},
                                                               {"x": w, "y": 0.0, "z": h, "led": n - 1}]}]
        elif sub.subentry_type == SUB_HUE:
            chans = await out.fetch_channels()
            item["levels"] = entry.runtime_data.presets.get(sid, {})
            item["area"] = out.config_id
            item["strips"] = strip_groups(chans)
            item["channels"] = []
            for c in chans:
                pos = c["position"]
                row, col = channel_zone(pos["x"], pos["z"], 6, 4)
                ch = c["channel"]
                cells = region_cells(out.overrides[ch], 6, 4) if ch in out.overrides else [row * 6 + col]
                item["channels"].append({"name": c["name"], "channel": ch, "member": member_key(c), "override": ch in out.overrides, "position": pos, "cells": cells})
            item["suggest"] = [{"kind": "point", "channel": c["channel"],
                                "x": round((c["position"]["x"] + 1) / 2 * w, 2),
                                "y": round((1 - c["position"]["y"]) / 2 * d, 2),
                                "z": round((c["position"]["z"] + 1) / 2 * h, 2)} for c in chans]
        elif sub.subentry_type == SUB_LIGHT:
            item["entities"] = list(sub.data.get(CONF_ENTITIES, []))
            item["cells"] = region_cells(sub.data[CONF_REGION], 6, 4)
            item["suggest"] = [{"kind": "point", "channel": None, "x": w / 2, "y": d / 2, "z": 1.0}]
        elif sub.subentry_type == SUB_TWINKLY:
            item["led_count"] = out.led_count or None
            item["suggest"] = [{"kind": "point", "channel": None, "x": round(w * 0.15, 2), "y": round(d * 0.15, 2), "z": 0.0}]
        outs.append(item)
    return outs


@websocket_api.websocket_command({vol.Required("type"): f"{DOMAIN}/room/get", vol.Optional("entry_id"): str})
@websocket_api.async_response
@_tells_outcome
async def ws_get(hass: HomeAssistant, connection, msg: dict) -> None:  # noqa: ANN001
    entry = _entry(hass, msg.get("entry_id"))
    if entry is None:
        connection.send_error(msg["id"], "not_found", "No loaded Sync Box entry")
        return
    async with _layout_lock(hass, entry.entry_id):
        state = await load_and_settle(hass, entry)
    room = state["live"]
    registry = er.async_get(hass)
    numbers = {key: registry.async_get_entity_id("number", DOMAIN, f"{entry.entry_id}_{key}")
               for key in ("smoothing", "snap")}
    connection.send_result(msg["id"], {"entry_id": entry.entry_id, "title": entry.title, "room": room, **describe(state),
                                       "numbers": numbers,
                                       "boxes": boxes(hass), "area": entry.runtime_data.area,
                                       "outputs": await _describe_outputs(hass, entry, room),
                                       "candidates": _candidates(hass, entry)})


COLOUR_MODES = {"hs", "xy", "rgb", "rgbw", "rgbww"}


def _candidates(hass: HomeAssistant, entry) -> dict:  # noqa: ANN001
    """Every WLED controller and every colour light in Home Assistant (any area) not already driven by this sync box."""
    from homeassistant.helpers import area_registry as ar, device_registry as dr

    used_hosts = {s.data.get(CONF_HOST) for s in entry.subentries.values() if s.subentry_type in (SUB_WLED, SUB_TWINKLY)}
    used_lights = {e for s in entry.subentries.values() if s.subentry_type == SUB_LIGHT for e in s.data.get(CONF_ENTITIES, [])}
    used_lights.update(entry.options.get(k) for k in ("tv_sync", "tv_brightness"))
    wled = [{"host": host, "title": name} for host, name in wled_names(hass).items() if host not in used_hosts]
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
                             subentry_type=SUB_WLED, title=wled_names(hass).get(host) or info.get("name") or host, unique_id=None)
    elif msg["kind"] == SUB_TWINKLY:
        from .config_flow import _twinkly_info

        host = (msg.get("host") or "").strip()
        info = await _twinkly_info(hass, host) if host else None
        if not info:
            connection.send_error(msg["id"], "cannot_connect", f"No Twinkly answering at {host}")
            return
        sub = ConfigSubentry(data=MappingProxyType({CONF_HOST: host, "tree_mapping": "side", "mirror": False,
                                                    "tree_height": 2.3}),
                             subentry_type=SUB_TWINKLY, title=info.get("device_name") or host, unique_id=None)
    else:
        ids = [e for e in msg.get("entity_id") or [] if hass.states.get(e)]
        if any(entry.options.get(k) in ids for k in ("tv_sync", "tv_brightness")):
            connection.send_error(msg["id"], "invalid", "A TV control cannot also be a sync output.")
            return
        if not ids:
            connection.send_error(msg["id"], "invalid", "Pick at least one light")
            return
        title = ", ".join(hass.states.get(e).name for e in ids)
        sub = ConfigSubentry(data=MappingProxyType({CONF_ENTITIES: ids, CONF_REGION: "all", CONF_RATE: 2.0,
                                                    CONF_TRANSITION: 0.5, CONF_RESTORE: True}),
                             subentry_type=SUB_LIGHT, title=title, unique_id=None)
    hass.config_entries.async_add_subentry(entry, sub)  # the entry reloads with the new output
    connection.send_result(msg["id"], {"output": sub.subentry_id, "title": sub.title})


@websocket_api.websocket_command({
    vol.Required("type"): f"{DOMAIN}/room/segments",
    vol.Required("count"): vol.All(int, vol.Range(min=1, max=100000)),
    vol.Required("text"): vol.All(str, vol.Length(max=8192)),
})
@callback
def ws_segments(hass, connection, msg) -> None:
    try:
        plan = segment_plan(msg["text"], msg["count"])
    except (LayoutError, ValueError) as err:
        connection.send_error(msg["id"], "invalid", str(err))
        return
    connection.send_result(msg["id"], plan)


_XY = vol.Schema({vol.Required("x"): vol.Coerce(float), vol.Required("y"): vol.Coerce(float)})
_POINT = vol.Schema({vol.Required("x"): vol.Coerce(float), vol.Required("y"): vol.Coerce(float),
                     vol.Required("z"): vol.Coerce(float), vol.Optional("led"): vol.Coerce(int)}, extra=vol.ALLOW_EXTRA)
_OBJECT = vol.Schema({
    vol.Required("id"): str, vol.Required("output"): str, vol.Required("kind"): vol.In(["point", "path"]),
    vol.Optional("cells"): vol.All([vol.All(int, vol.Range(min=0, max=23))], vol.Length(max=24), vol.Unique()),
    vol.Optional("follow_tv"): bool,
    vol.Optional("inherit"): bool,
    vol.Optional("member"): str,
    vol.Optional("gain"): vol.All(int, vol.Range(min=0, max=100)),
    vol.Optional("sampling"): vol.In(["average", "dominant", "brightest", "vibrant"]),
    vol.Optional("ring"): {
        vol.Optional("breaks"): vol.All([vol.All(int, vol.Range(min=0,max=99999))], vol.Length(min=4,max=4)),
        vol.Optional("frame"): bool, vol.Optional("locked"): bool,
        vol.Optional("wall"): bool, vol.Optional("facing"): vol.All(vol.Coerce(float), vol.Range(min=0,max=360)),
        vol.Required("axis"): vol.In(["horizontal", "vertical", "around"]),
        vol.Required("start"): vol.All(vol.Coerce(float), vol.Range(min=0, max=360)),
        vol.Required("reverse"): bool,
        vol.Required("width"): vol.All(vol.Coerce(float), vol.Range(min=.05, max=50)),
        vol.Required("depth"): vol.All(vol.Coerce(float), vol.Range(min=.05, max=50)),
    },
    vol.Optional("mapping"): vol.In(["configured", "position", "zones", "advanced"]),
    vol.Optional("area"): str, vol.Optional("service"): str,
    vol.Optional("channels"): vol.All([int], vol.Length(min=2, max=256), vol.Unique()),
    vol.Optional("segments"): vol.All(str, vol.Length(max=8192)),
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
    vol.Optional("tags"): _TAGS,
    vol.Optional("area_ref"): str, vol.Optional("area_config"): str,
    vol.Optional("levels"): {str: vol.All(int, vol.Range(min=0, max=100))},
    vol.Optional("pause_unplaced"): bool,
    vol.Optional("preserve_segments"): bool,
    vol.Optional("snap_tv"): bool,
    vol.Optional("guides"): bool, vol.Optional("snap_height"): bool,
    vol.Optional("viewer"): _XY,
    vol.Optional("walls"): vol.All([_XY], vol.Length(min=3, max=256)),
    vol.Optional("tv"): vol.Schema({vol.Optional("x"): vol.Coerce(float), vol.Optional("y"): vol.Coerce(float),
                                    vol.Optional("bottom"): vol.All(vol.Coerce(float), vol.Range(min=0)),
                                    vol.Optional("angle"): vol.Coerce(float),
                                    vol.Optional("wall"): vol.In(["front", "right", "back", "left"]),
                                    vol.Optional("pos"): vol.Coerce(float),
                                    vol.Required("width"): vol.All(vol.Coerce(float), vol.Range(min=0.1))}),
}, extra=vol.ALLOW_EXTRA)


@websocket_api.websocket_command({
    vol.Required("type"): f"{DOMAIN}/room/layout",
    vol.Required("entry_id"): str,
    vol.Optional("name", default=""): str,
    vol.Optional("backup"): str,
    vol.Required("action"): vol.In(["preview", "delete", "tags"]),
    vol.Optional("preview_revision"): _VERSION,
    vol.Optional("tags"): _TAGS,
})
@websocket_api.require_admin
@websocket_api.async_response
@_tells_outcome
async def ws_layout(hass, connection, msg) -> None:
    """Read a draft, or remove a named copy. Never apply either operation to the lights."""
    entry = _entry(hass, msg["entry_id"])
    if entry is None:
        connection.send_error(msg["id"], "not_found", "Box unavailable.")
        return
    name, engine = msg["name"], entry.runtime_data
    async with _layout_lock(hass, entry.entry_id):
        state = await load_and_settle(hass, entry)
        presets = state["presets"]
        if "backup" in msg:
            room = next((b["room"] for b in state["backups"] if b["id"] == msg["backup"]), None)
        else:
            room = presets.get(name) if name else state["live"]
        if room is None:
            connection.send_error(msg["id"], "not_found", "Layout not found. Refresh the card.")
            return
        if msg["action"] in ("delete", "tags"):
            if "backup" in msg or not name:
                connection.send_error(msg["id"], "invalid", "This layout is protected.")
                return
            if "preview_revision" not in msg:
                connection.send_error(msg["id"], *_OUTDATED)
                return
            if msg["preview_revision"] != state["library_version"]:
                connection.send_error(msg["id"], "changed", "Layouts changed. Save any edits under a new name and refresh the list.")
                return
            if msg["action"] == "tags":
                presets[name]["tags"] = msg.get("tags", [])
            else:
                del presets[name]
            await _save_presets(hass, entry, state, name if msg["action"] == "delete" else None)
            room = None
        result = {"room": room, "area": engine.area, **describe(state)}
    if room is not None:
        result["outputs"] = await _describe_outputs(hass, entry, room)
    connection.send_result(msg["id"], result)


@websocket_api.websocket_command({vol.Required("type"): f"{DOMAIN}/room/save", vol.Optional("entry_id"): str,
                                  vol.Optional("trial"): bool,
                                  vol.Optional("trial_mode"): vol.In(["temporary_live", "rainbow"]),
                                  vol.Optional("source_name"): str,
                                  vol.Optional("as_name"): vol.All(str, vol.Length(max=48)),
                                  vol.Optional("replace_name"): vol.All(str, vol.Length(min=1, max=48)),
                                  vol.Optional("preview_revision"): _VERSION,
                                  vol.Optional("live_revision"): _VERSION,
                                  vol.Required("room"): dict})
@websocket_api.require_admin
@websocket_api.async_response
@_tells_outcome
async def ws_save(hass: HomeAssistant, connection, msg: dict) -> None:  # noqa: ANN001
    replacing = "replace_name" in msg
    if (("trial_mode" in msg and (not msg.get("trial") or not msg.get("entry_id")))
            or (replacing and (not msg.get("entry_id") or "as_name" not in msg))
            or ("as_name" in msg and (msg.get("trial") or "source_name" in msg))):
        connection.send_error(msg["id"], "invalid", "Save a layout separately from trying or applying it.")
        return
    entry = _entry(hass, msg.get("entry_id"))
    if entry is None:
        connection.send_error(msg["id"], "not_found", "No loaded Sync Box entry")
        return
    try:
        room = _ROOM(msg["room"])
    except vol.Invalid as err:
        connection.send_error(msg["id"], "invalid", str(err))
        return
    try:
        room.pop("active_copy", None)
        if room.get("area_ref") and "levels" in room:
            room["levels"] = {**entry.runtime_data.presets.get(room["area_ref"], {}), **room["levels"]}
        validate_plan(room)
        bind_area(entry.runtime_data, room)
        for obj in room["objects"]:
            if obj.get("mapping") == "zones" and not obj.get("cells"):
                raise ValueError("Choose at least one screen zone or switch back to Configured.")
            if obj.get("mapping") == "advanced":
                if not obj.get("segments") or obj["kind"] != "path":
                    raise ValueError("Validate your advanced segments first.")
                if not obj.get("service") and (sub := entry.subentries.get(obj["output"])):
                    if sub.subentry_type != SUB_WLED:
                        raise ValueError("Select a strip first.")
                    parse_segments(obj["segments"], int(sub.data[CONF_LED_COUNT]))
            if obj["kind"] == "point":
                if not {"x", "y", "z"} <= obj.keys():
                    raise ValueError("A lamp needs a position.")
            else:
                points = obj.get("points", [])
                if len(points) < 2 or any(not 0 <= p.get("led", -1) <= 99999 for p in points):
                    raise ValueError("A strip needs at least two numbered points.")
                if obj.get("close_led") is not None and not 0 <= obj["close_led"] <= 99999:
                    raise ValueError("Invalid closing LED.")
            if obj.get("service") or obj.get("channels"):
                if not obj.get("service") or not obj.get("channels") or obj["kind"] != "path":
                    raise ValueError("Invalid Hue strip.")
                if obj.get("segments"):
                    segment_plan(obj["segments"], len(obj["channels"]))
    except (ValueError, LayoutError) as err:
        connection.send_error(msg["id"], "invalid", str(err))
        return
    async with _layout_lock(hass, entry.entry_id):
        state = await load_and_settle(hass, entry)
        presets = state["presets"]
        engine = entry.runtime_data
        if engine.trial:
            connection.send_error(msg["id"], "busy", "Finish the current trial first.")
            return
        up_to_date = msg.get("preview_revision") == state["library_version"]
        if "as_name" not in msg:
            if "live_revision" not in msg:
                connection.send_error(msg["id"], *_OUTDATED)
                return
            if msg["live_revision"] != state["live_version"]:
                connection.send_error(msg["id"], "live_changed", "The live layout changed since you opened this drawing.")
                return
        # Only call it by the preset's name if it still is that preset.
        if (source := msg.get("source_name")) in presets and (up_to_date or same_plan(room, presets[source])):
            room["active_copy"] = source
        if msg.get("trial"):
            if room.get("area_ref", engine.area) != engine.area:
                connection.send_error(msg["id"], "area", "Try a layout for the active Hue area to avoid interrupting its stream.")
                return
            mode = msg.get("trial_mode", "live")
            if mode != "rainbow" and not engine.streaming:
                connection.send_error(msg["id"], "no_frames", "No TV colours received. Check the selected box, Wi-Fi sync and playback.")
                return
            if mode == "live" and not engine.enabled:
                connection.send_error(msg["id"], "sync_off", "Receiving TV colours, but Screen sync is off for this box.")
                return
            token = uuid4().hex
            def expire():
                if entry.state is ConfigEntryState.LOADED and engine is entry.runtime_data:
                    hass.async_create_task(finish_trial(hass, entry, token, False))
            engine.trial = {"token": token, "mode": mode, "timer": hass.loop.call_later(30, expire),
                            "previous": engine.room, "draft": room, "live_version": state["live_version"],
                            "until": time.monotonic() + 30}
            engine.room = room
            apply_room(engine, room)
            connection.send_result(msg["id"], {"token": token, "seconds": 30, "mode": mode})
            return
        if "as_name" in msg:
            name = msg["as_name"].strip()
            if not name or name.casefold().startswith("@area:") or (not replacing and name.casefold() in _RESERVED):
                connection.send_error(msg["id"], "invalid", "Choose a different layout name.")
                return
            if replacing:
                if "preview_revision" not in msg:
                    connection.send_error(msg["id"], *_OUTDATED)
                    return
                if name != msg["replace_name"] or name not in presets or not up_to_date:
                    connection.send_error(msg["id"], "changed", "Layouts changed. Preview again or save under a new name.")
                    return
                previous = presets[name]
                if any(key in previous and previous[key] != room.get(key) for key in ("area_ref", "area_config")):
                    connection.send_error(msg["id"], "area", "Save under a new name to use a different Hue reference.")
                    return
                if "tags" not in room and "tags" in previous:
                    room["tags"] = previous["tags"]
            elif any(name.casefold() == k.casefold() for k in presets):
                connection.send_error(msg["id"], "invalid", "Choose a new layout name.")
                return
            changed = name not in presets or not same_plan(presets[name], room)
            presets[name] = room
            await _save_presets(hass, entry, state, name if changed else None)
        else:
            await commit_room(hass, entry, room, state)
        # "stale": someone else changed the presets first, so this card still can't overwrite the others.
        connection.send_result(msg["id"], {"saved": True, "stale": not up_to_date, **describe(state)})


@websocket_api.websocket_command({
    vol.Required("type"): f"{DOMAIN}/room/live",
    vol.Optional("entry_id"): str,
    vol.Optional("colours", default=True): bool,
})
@callback
def ws_live(hass: HomeAssistant, connection, msg: dict) -> None:  # noqa: ANN001
    """Keep legacy colour subscribers working and let static cards follow changes only."""
    entry = _entry(hass, msg.get("entry_id"))
    if entry is None:
        connection.send_error(msg["id"], "not_found", "No loaded Sync Box entry")
        return

    colours = msg.get("colours", True)
    last_positions = last_status = None

    @callback
    def push(_now) -> None:  # noqa: ANN001
        # An output edit can reload the box while the dashboard stays open.
        active = hass.config_entries.async_get_entry(entry.entry_id)
        if not active or active.state is not ConfigEntryState.LOADED:
            return
        engine = active.runtime_data
        nonlocal last_positions, last_status
        hue = engine.output(engine.area) if engine.area else None
        changes = {}
        if hue and hue.positions is not last_positions:
            last_positions = hue.positions
            changes = {"positions": {str(ch): {"position": pos, "member": hue.members.get(ch)}
                                     for ch,pos in hue.positions.items()}}
        status = {
            "streaming": engine.streaming, "enabled": engine.enabled,
            "area": engine.area, "revision": engine.revision, "live_revision": engine.live_revision,
            "trial": max(0, int(engine.trial["until"] - time.monotonic() + .999)) if engine.trial else 0,
        }
        if status == last_status and not changes and not (colours and engine.streaming):
            return
        last_status = status
        if colours:
            f, cur = engine.frame, engine.zones
            changes.update({
                "cols": f.cols if f else 6, "rows": f.rows if f else 4,
                "zones": [[int(c) for c in z] for z in cur] if (cur and engine.streaming) else None,
            })
        connection.send_message(websocket_api.event_message(msg["id"], {**status, **changes}))

    connection.subscriptions[msg["id"]] = async_track_time_interval(
        hass, push, timedelta(seconds=LIVE_INTERVAL if colours else 1))
    connection.send_result(msg["id"])
    push(None)


def show_state(engine, state):
    """Report what is stored, never something that is still waiting to be."""
    engine.layout_names = list(state["presets"])
    engine.revision, engine.live_revision = state["library_version"], state["live_version"]


async def _save_presets(hass, entry, state, changed=None):
    """Called with the entry lock. ``changed`` names a preset whose content is new or gone."""
    engine, live = entry.runtime_data, state["live"]
    preset = state["presets"].get(changed)
    renounce = changed and live.get("active_copy") == changed and not (preset and same_plan(live, preset))
    if renounce:
        del live["active_copy"]  # the lights still show what the preset used to be
    state["library_version"] = new_version()

    async def store():
        await async_save_state(hass, entry.entry_id, state)
        if renounce:
            (engine.trial["previous"] if engine.trial else engine.room).pop("active_copy", None)
        settled(hass, entry.entry_id)
        show_state(engine, state)
        with _already_stored("telling the entities"):
            engine._on_status()

    await _finish(hass, store())


def bind_area(engine, room):
    """A saved reference may never silently target a replacement area."""
    sid = room.get("area_ref") or engine.area
    if not sid:
        return
    output = engine.output(sid)
    if sid not in engine.presets or not output or room.get("area_config", output.config_id) != output.config_id:
        raise ValueError("The referenced Hue area changed. Choose a current area first.")
    room.update(area_ref=sid, area_config=output.config_id)


async def commit_room(hass, entry, room, state):
    """Called with the entry lock. Nothing changes, on the lights or in memory, until it is stored."""
    engine = entry.runtime_data
    bind_area(engine, room)
    if room.get("active_copy") not in state["presets"]:
        room.pop("active_copy", None)
    previous = dict(state["live"])
    if engine.area and not previous.get("area_ref"):
        try:
            bind_area(engine, previous)
        except ValueError:
            pass  # its area is gone; keep the plan as it was
    replace_live(state, room, previous)

    async def store():
        await async_save_state(hass, entry.entry_id, state)
        await _run_stored(engine, state)
        settled(hass, entry.entry_id)

    await _finish(hass, store())


async def finish_trial(hass, entry, token, keep):
    """Return the stored lists and versions after a Keep, True after a restore, or False if it had ended."""
    async with _layout_lock(hass, entry.entry_id):
        return await _finish(hass, _end_trial(hass, entry, token, keep))


async def _end_trial(hass, entry, token, keep):
    engine = entry.runtime_data
    trial = engine.trial
    if not trial or token != trial["token"]:
        return False
    committed = None
    try:
        if keep and time.monotonic() < trial["until"]:
            state = await load_and_settle(hass, entry)
            if state["live_version"] == trial["live_version"]:
                await commit_room(hass, entry, trial["draft"], state)
                committed = describe(state)  # read before another writer gets the lock
    finally:
        trial["timer"].cancel()
        engine.trial = None
        if not committed:
            engine.room = trial["previous"]
            apply_room(engine, engine.room)
        if trial["mode"] != "live" and not (engine.enabled and engine.streaming):
            for output in engine.outputs:
                try:
                    await output.stop()
                except Exception:  # noqa: BLE001 - still restore the rest of the room
                    _LOGGER.exception("Could not stop trial on %s", output.title)
    return (committed or False) if keep else True


@websocket_api.websocket_command({
    vol.Required("type"): f"{DOMAIN}/room/trial", vol.Required("entry_id"): str,
    vol.Required("token"): str, vol.Required("keep"): bool,
})
@websocket_api.require_admin
@websocket_api.async_response
@_tells_outcome
async def ws_trial(hass, connection, msg):
    entry = _entry(hass, msg["entry_id"])
    if entry is None:
        connection.send_error(msg["id"], "not_found", "Box unavailable.")
        return
    if not (result := await finish_trial(hass, entry, msg["token"], msg["keep"])):
        connection.send_error(msg["id"], "expired", "The trial has ended.")
        return
    connection.send_result(msg["id"], result if msg["keep"] else None)


@websocket_api.websocket_command({
    vol.Required("type"): f"{DOMAIN}/room/identify", vol.Required("entry_id"): str,
    vol.Required("output"): str, vol.Optional("channels"): [int],
    vol.Optional("first"): int, vol.Optional("last"): int, vol.Optional("section"): bool,
})
@websocket_api.require_admin
@websocket_api.async_response
async def ws_identify(hass, connection, msg):
    """Highlight a light in the running stream. WLED and Hue can also flash without one. No switch or setting changes."""
    entry = _entry(hass, msg["entry_id"])
    output = entry.runtime_data.output(msg["output"]) if entry else None
    if not output:
        connection.send_error(msg["id"], "inactive", "This light isn’t connected to the box any more.")
        return
    leds = (msg["first"], msg["last"]) if "first" in msg and "last" in msg else None
    section = msg.get("section", False)
    if section and (not hasattr(output, "mapper") or not leds or not 0 <= leds[0] <= leds[1] < output.led_count):
        connection.send_error(msg["id"], "invalid", "Check this strip’s first and last LED numbers.")
        return
    # The last tick may be from just before sync ended; a highlight must not wait for the next session.
    output.live = output.live and entry.runtime_data.feeds(output, entry.runtime_data.streaming)
    if not output.live and not output.flashes_alone:
        connection.send_error(msg["id"], "inactive",
                              "This light flashes only while it’s syncing. WLED and Hue outputs can flash at any time.")
        return
    if hasattr(output, "config_id"):
        channels = set(msg.get("channels", []))
        if not channels or output.live and not (output.active and channels.issubset(output._channels)):
            connection.send_error(msg["id"], "inactive", "Choose a light in the active Hue area.")
            return
        output.identify_channels = channels
    output.identify_range, output.check_section = leds, section
    output.identify_until = time.monotonic() + (4 if section else IDENTIFY_FOR)
    if not output.live:
        try:
            await output.flash(set(msg.get("channels", [])))
        except (HueStreamError, aiohttp.ClientError, TimeoutError, KeyError) as err:
            _LOGGER.debug("Could not identify %s: %s", output.title, err)
            connection.send_error(msg["id"], "inactive", "The Hue bridge didn’t flash this light. Try again.")
            return
    connection.send_result(msg["id"])
