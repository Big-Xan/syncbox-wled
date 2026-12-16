"""Sync Box → WLED: mirror a Tuya HDMI sync box's screen colours onto WLED."""
from __future__ import annotations

from homeassistant.config_entries import ConfigEntry
from homeassistant.const import Platform
from homeassistant.core import HomeAssistant
from homeassistant.helpers.dispatcher import async_dispatcher_send

from .const import (
    CONF_DIRECTION, CONF_HOST, CONF_LED_COUNT, CONF_OFFSET, CONF_SIDE_1, CONF_SIDE_2, CONF_SIDE_3,
    CONF_SIDE_4, CONF_START_CORNER, signal_update,
)
from .engine import SyncEngine
from .layout import LoopLayout

PLATFORMS = [Platform.SWITCH, Platform.NUMBER, Platform.SENSOR, Platform.BINARY_SENSOR]

type SyncBoxConfigEntry = ConfigEntry[SyncEngine]


def layout_from(cfg: dict) -> LoopLayout:
    return LoopLayout(
        start_corner=cfg[CONF_START_CORNER],
        direction=cfg[CONF_DIRECTION],
        side_lengths=(int(cfg[CONF_SIDE_1]), int(cfg[CONF_SIDE_2]), int(cfg[CONF_SIDE_3]), int(cfg[CONF_SIDE_4])),
        offset=int(cfg.get(CONF_OFFSET, 0)),
    )


async def async_setup_entry(hass: HomeAssistant, entry: SyncBoxConfigEntry) -> bool:
    cfg = {**entry.data, **entry.options}
    engine = SyncEngine(
        cfg[CONF_HOST],
        int(cfg[CONF_LED_COUNT]),
        layout_from(cfg),
        lambda: async_dispatcher_send(hass, signal_update(entry.entry_id)),
    )
    await engine.start()
    entry.runtime_data = engine
    entry.async_on_unload(entry.add_update_listener(_reload))
    await hass.config_entries.async_forward_entry_setups(entry, PLATFORMS)
    return True


async def _reload(hass: HomeAssistant, entry: SyncBoxConfigEntry) -> None:
    await hass.config_entries.async_reload(entry.entry_id)


async def async_unload_entry(hass: HomeAssistant, entry: SyncBoxConfigEntry) -> bool:
    ok = await hass.config_entries.async_unload_platforms(entry, PLATFORMS)
    if ok:
        await entry.runtime_data.stop()
    return ok
