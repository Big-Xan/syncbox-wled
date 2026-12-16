"""Sync on/off."""
from __future__ import annotations

from homeassistant.components.switch import SwitchEntity
from homeassistant.helpers.restore_state import RestoreEntity

from .entity import SyncBoxEntity


async def async_setup_entry(hass, entry, async_add_entities) -> None:  # noqa: ANN001
    async_add_entities([SyncSwitch(entry, "sync")])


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
