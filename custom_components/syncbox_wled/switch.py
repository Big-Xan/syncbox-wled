"""Sync on/off."""
from __future__ import annotations

from homeassistant.components.switch import SwitchEntity
from homeassistant.helpers.restore_state import RestoreEntity

from .entity import OutputEntity, SyncBoxEntity, output_subentries


async def async_setup_entry(hass, entry, async_add_entities) -> None:  # noqa: ANN001
    async_add_entities([SyncSwitch(entry, "sync")])
    for sid in output_subentries(entry):
        async_add_entities([OutputSwitch(entry, sid, "enabled")], config_subentry_id=sid)


class SyncSwitch(SyncBoxEntity, SwitchEntity, RestoreEntity):
    """Master switch for every output."""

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
        for o in self.engine.outputs:
            await o.stop()  # release Hue lamps / restore plain lights right away
        self.async_write_ha_state()


class OutputSwitch(OutputEntity, SwitchEntity, RestoreEntity):
    """Turn one output on/off."""

    _attr_icon = "mdi:lamps"

    async def async_added_to_hass(self) -> None:
        await super().async_added_to_hass()
        if (last := await self.async_get_last_state()) is not None:
            self.output.enabled = last.state != "off"

    @property
    def is_on(self) -> bool:
        return self.output.enabled

    @property
    def extra_state_attributes(self) -> dict:
        o = self.output
        attrs = {"placed_in_room": not o.idle}
        if hasattr(o, "active"):
            attrs.update(streaming=o.active, last_error=o.error)
        return attrs

    async def async_turn_on(self, **kwargs) -> None:  # noqa: ANN003
        self.output.enabled = True
        self.async_write_ha_state()

    async def async_turn_off(self, **kwargs) -> None:  # noqa: ANN003
        self.output.enabled = False
        await self.output.stop()
        self.async_write_ha_state()
