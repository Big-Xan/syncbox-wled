"""Shared entity base."""
from __future__ import annotations

from homeassistant.config_entries import ConfigEntry
from homeassistant.core import callback
from homeassistant.helpers.device_registry import DeviceInfo
from homeassistant.helpers.dispatcher import async_dispatcher_connect
from homeassistant.helpers.entity import Entity

from .const import CONF_HOST, CONF_HUE_HOST, DOMAIN, SUB_HUE, SUB_TWINKLY, SUB_WLED, signal_update
from .engine import SyncEngine


class SyncBoxEntity(Entity):
    _attr_has_entity_name = True
    _attr_should_poll = False

    def __init__(self, entry: ConfigEntry, key: str) -> None:
        self.engine: SyncEngine = entry.runtime_data
        self._entry = entry
        self._attr_unique_id = f"{entry.entry_id}_{key}"
        self._attr_translation_key = key
        self._attr_device_info = DeviceInfo(
            identifiers={(DOMAIN, entry.entry_id)},
            name=entry.title,
            manufacturer="Sync Box → WLED",
            model="HDMI sync box",
        )

    async def async_added_to_hass(self) -> None:
        await super().async_added_to_hass()
        self.async_on_remove(async_dispatcher_connect(self.hass, signal_update(self._entry.entry_id), self._update))

    @callback
    def _update(self) -> None:
        self.async_write_ha_state()


class OutputEntity(SyncBoxEntity):
    """Entity belonging to one output (config sub-entry); gets its own device."""

    def __init__(self, entry: ConfigEntry, subentry_id: str, key: str) -> None:
        super().__init__(entry, key)
        sub = entry.subentries[subentry_id]
        self.output = self.engine.output(subentry_id)
        self._attr_unique_id = f"{entry.entry_id}_{subentry_id}_{key}"
        url = None
        if sub.subentry_type in (SUB_WLED, SUB_TWINKLY):
            url = f"http://{sub.data[CONF_HOST]}"
        elif sub.subentry_type == SUB_HUE:
            url = f"https://{sub.data[CONF_HUE_HOST]}"
        self._attr_device_info = DeviceInfo(
            identifiers={(DOMAIN, f"{entry.entry_id}_{subentry_id}")},
            name=sub.title,
            manufacturer="Sync Box → WLED",
            model=f"{sub.subentry_type} output",
            configuration_url=url,
        )


def output_subentries(entry: ConfigEntry):  # noqa: ANN201
    """(subentry_id) for every output that was built successfully."""
    return [sid for sid in entry.subentries if entry.runtime_data.output(sid) is not None]
