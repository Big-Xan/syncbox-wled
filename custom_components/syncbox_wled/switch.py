"""Sync on/off."""
from __future__ import annotations

from homeassistant.components.switch import SwitchEntity
from homeassistant.helpers.restore_state import RestoreEntity

from .entity import SyncBoxEntity


async def async_setup_entry(hass, entry, async_add_entities) -> None:  # noqa: ANN001
    ents = [SyncSwitch(entry, "sync")]
    if entry.runtime_data.hue is not None:
        ents.append(HueSwitch(entry, "hue_sync"))
    async_add_entities(ents)


class SyncSwitch(SyncBoxEntity, SwitchEntity, RestoreEntity):
    async def async_added_to_hass(self) -> None:
        await super().async_added_to_hass()
        if (last := await self.async_get_last_state()) is not None:
            self.engine.enabled = last.state != "off"

    @property
    def is_on(self) -> bool:
        return self.engine.enabled

    async def async_turn_on(self, **kwargs) -> None:  # noqa: ANN003
        self.engine.enabled = True
        self.async_write_ha_state()

    async def async_turn_off(self, **kwargs) -> None:  # noqa: ANN003
        self.engine.enabled = False
        self.async_write_ha_state()


class HueSwitch(SyncBoxEntity, SwitchEntity, RestoreEntity):
    """Stream to the Hue entertainment area (lamps are locked to sync while streaming)."""

    _attr_icon = "mdi:lamps"

    async def async_added_to_hass(self) -> None:
        await super().async_added_to_hass()
        if (last := await self.async_get_last_state()) is not None:
            self.engine.hue_enabled = last.state != "off"

    @property
    def is_on(self) -> bool:
        return self.engine.hue_enabled

    @property
    def extra_state_attributes(self) -> dict:
        hue = self.engine.hue
        return {"streaming": hue.active, "last_error": hue.error} if hue else {}

    async def async_turn_on(self, **kwargs) -> None:  # noqa: ANN003
        self.engine.hue_enabled = True
        self.async_write_ha_state()

    async def async_turn_off(self, **kwargs) -> None:  # noqa: ANN003
        self.engine.hue_enabled = False
        if self.engine.hue:
            await self.engine.hue.stop()
        self.async_write_ha_state()
