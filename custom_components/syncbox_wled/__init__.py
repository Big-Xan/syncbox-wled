"""Sync Box → WLED: mirror a Tuya HDMI sync box's screen colours onto WLED, Hue and other lights.

One config entry per sync box; every light/strip it drives is a config sub-entry
("output") of type wled, hue or light.
"""
from __future__ import annotations

import logging
from types import MappingProxyType

from homeassistant.config_entries import ConfigEntry, ConfigSubentry
from homeassistant.const import Platform
from homeassistant.core import HomeAssistant
from homeassistant.exceptions import ConfigEntryError, ConfigEntryNotReady
from homeassistant.helpers import config_validation as cv, entity_registry as er
from homeassistant.helpers.aiohttp_client import async_get_clientsession
from homeassistant.helpers.dispatcher import async_dispatcher_send

from .const import (
    CONF_BOX_IP, CONF_DIRECTION, CONF_ENTITIES, CONF_HOST, CONF_HUE_APP_KEY, CONF_HUE_CLIENT_KEY, CONF_HUE_CONFIG, CONF_HUE_HOST,
    CONF_HUE_OVERRIDES, CONF_LED_COUNT, CONF_MODE, CONF_OFFSET, CONF_RATE, CONF_REGION, CONF_RESTORE, CONF_SEGMENTS,
    CONF_SIDE_1, CONF_SIDE_2, CONF_SIDE_3, CONF_SIDE_4, CONF_START_CORNER, CONF_TRANSITION, DOMAIN, SUB_HUE,
    SUB_LIGHT, SUB_TWINKLY, SUB_WLED, CONF_MIRROR, CONF_TREE_HEIGHT, CONF_TREE_MAPPING, signal_update,
)
from .engine import BoxReceiver, SyncEngine
from .hue_output import HueOutput
from .layout import LoopLayout, Mapper
from .outputs import LightOutput, WledOutput
from .regions import SegmentMapper, parse_segments
from .layout_store import LayoutStorageError, LayoutStoreError, async_load_state, settled
from .repairs import clear_suggestion, update_suggestion
from .room import _layout_lock, apply_room, async_setup_room_api, show_state

_LOGGER = logging.getLogger(__name__)

CONFIG_SCHEMA = cv.config_entry_only_config_schema(DOMAIN)
PLATFORMS = [Platform.SELECT, Platform.SWITCH, Platform.NUMBER, Platform.SENSOR, Platform.BINARY_SENSOR]
WLED_KEYS = (CONF_HOST, CONF_LED_COUNT, CONF_START_CORNER, CONF_DIRECTION, CONF_SIDE_1, CONF_SIDE_2, CONF_SIDE_3,
             CONF_SIDE_4, CONF_OFFSET)
HUE_KEYS = (CONF_HUE_HOST, CONF_HUE_APP_KEY, CONF_HUE_CLIENT_KEY, CONF_HUE_CONFIG)

type SyncBoxConfigEntry = ConfigEntry[SyncEngine]


def layout_from(cfg: dict) -> LoopLayout:
    return LoopLayout(
        start_corner=cfg[CONF_START_CORNER],
        direction=cfg[CONF_DIRECTION],
        side_lengths=(int(cfg[CONF_SIDE_1]), int(cfg[CONF_SIDE_2]), int(cfg[CONF_SIDE_3]), int(cfg[CONF_SIDE_4])),
        offset=int(cfg.get(CONF_OFFSET, 0)),
    )


def parse_overrides(text: str) -> dict[int, str]:
    """'0=left' per line -> {0: 'left'}."""
    out: dict[int, str] = {}
    for line in (text or "").splitlines():
        line = line.split("#", 1)[0].strip()
        if line:
            ch, _, region = line.partition("=")
            out[int(ch)] = region.strip()
    return out


def build_output(hass: HomeAssistant, sub: ConfigSubentry):  # noqa: ANN201
    d = sub.data
    if sub.subentry_type == SUB_WLED:
        leds = int(d[CONF_LED_COUNT])
        mapper = (SegmentMapper(parse_segments(d[CONF_SEGMENTS], leds), leds) if d.get(CONF_MODE) == "segments"
                  else Mapper(layout_from(d), leds))
        return WledOutput(sub.subentry_id, sub.title, d[CONF_HOST], leds, mapper)
    if sub.subentry_type == SUB_HUE:
        return HueOutput(sub.subentry_id, sub.title, async_get_clientsession(hass, verify_ssl=False),
                         d[CONF_HUE_HOST], d[CONF_HUE_APP_KEY], d[CONF_HUE_CLIENT_KEY], d[CONF_HUE_CONFIG],
                         parse_overrides(d.get(CONF_HUE_OVERRIDES, "")))
    if sub.subentry_type == SUB_LIGHT:
        return LightOutput(hass, sub.subentry_id, sub.title, list(d[CONF_ENTITIES]), d[CONF_REGION],
                           float(d.get(CONF_RATE, 2)), float(d.get(CONF_TRANSITION, 0.5)), bool(d.get(CONF_RESTORE, True)))
    if sub.subentry_type == SUB_TWINKLY:
        from .twinkly_output import TwinklyOutput
        return TwinklyOutput(sub.subentry_id, sub.title, async_get_clientsession(hass), d[CONF_HOST],
                             d.get(CONF_TREE_MAPPING, "side"), bool(d.get(CONF_MIRROR, False)),
                             float(d.get(CONF_TREE_HEIGHT, 2.3)))
    return None


async def async_setup(hass: HomeAssistant, config: dict) -> bool:
    await async_setup_room_api(hass)
    return True


async def async_migrate_entry(hass: HomeAssistant, entry: ConfigEntry) -> bool:
    """v1 (one WLED + optional Hue in data/options) -> v2 (sync box entry + output sub-entries)."""
    if entry.version == 1:
        cfg = {**entry.data, **entry.options}
        wled = ConfigSubentry(data=MappingProxyType({**{k: cfg[k] for k in WLED_KEYS if k in cfg}, CONF_MODE: "loop"}),
                              subentry_type=SUB_WLED, title=f"WLED {cfg[CONF_HOST]}", unique_id=f"wled_{cfg[CONF_HOST]}")
        hass.config_entries.async_add_subentry(entry, wled)
        if cfg.get(CONF_HUE_CONFIG):
            hue = ConfigSubentry(data=MappingProxyType({k: cfg[k] for k in HUE_KEYS}), subentry_type=SUB_HUE,
                                 title="Hue entertainment area", unique_id=f"hue_{cfg[CONF_HUE_CONFIG]}")
            hass.config_entries.async_add_subentry(entry, hue)
            reg = er.async_get(hass)
            if eid := reg.async_get_entity_id("switch", DOMAIN, f"{entry.entry_id}_hue_sync"):
                reg.async_update_entity(eid, new_unique_id=f"{entry.entry_id}_{hue.subentry_id}_enabled",
                                        config_subentry_id=hue.subentry_id)
        hass.config_entries.async_update_entry(entry, data={}, options={}, unique_id=DOMAIN, version=2)
        _LOGGER.info("Migrated Sync Box entry to v2 (outputs as sub-entries)")
    return True


async def async_setup_entry(hass: HomeAssistant, entry: SyncBoxConfigEntry) -> bool:
    engine = SyncEngine(lambda: async_dispatcher_send(hass, signal_update(entry.entry_id)),
                        entry.options.get(CONF_BOX_IP), hass.data.setdefault(f"{DOMAIN}_receiver", BoxReceiver()))
    if entry.options.get(CONF_BOX_IP):
        engine.on_sources = lambda found, silent: update_suggestion(hass, entry, engine, found, silent)
    for sub in entry.subentries.values():
        try:
            if (out := build_output(hass, sub)) is not None:
                engine.outputs.append(out)
                if sub.subentry_type == SUB_HUE:
                    engine.presets[sub.subentry_id] = sub.data.get("preset", {})
        except Exception:  # noqa: BLE001 - a broken output must not take the box down
            _LOGGER.exception("Could not set up output %s", sub.title)
    async with _layout_lock(hass, entry.entry_id):  # a save may still be finishing during a reload
        try:
            state = await async_load_state(hass, entry.entry_id)
        except LayoutStoreError as err:
            for out in engine.outputs:
                out.close()
            retry = isinstance(err, LayoutStorageError)  # a damaged file needs the user first
            raise (ConfigEntryNotReady if retry else ConfigEntryError)(str(err)) from err
        engine.room = state["live"]
        settled(hass, entry.entry_id)
        show_state(engine, state)
        apply_room(engine, engine.room)
        entry.runtime_data = engine
    entry.async_on_unload(entry.add_update_listener(_reload))
    await hass.config_entries.async_forward_entry_setups(entry, PLATFORMS)
    try:
        await engine.start()
    except Exception:
        await hass.config_entries.async_unload_platforms(entry, PLATFORMS)
        await engine.stop()
        raise
    return True


async def _reload(hass: HomeAssistant, entry: SyncBoxConfigEntry) -> None:
    await hass.config_entries.async_reload(entry.entry_id)


async def async_unload_entry(hass: HomeAssistant, entry: SyncBoxConfigEntry) -> bool:
    ok = await hass.config_entries.async_unload_platforms(entry, PLATFORMS)
    if ok:
        await entry.runtime_data.stop()
        clear_suggestion(hass, entry)
    return ok
