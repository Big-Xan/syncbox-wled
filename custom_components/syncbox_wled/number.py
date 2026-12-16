"""Brightness, smoothing and snap threshold."""
from __future__ import annotations

from dataclasses import dataclass

from homeassistant.components.number import NumberEntityDescription, NumberMode, RestoreNumber
from homeassistant.const import PERCENTAGE, EntityCategory

from .entity import SyncBoxEntity


@dataclass(frozen=True, kw_only=True)
class SyncNumberDescription(NumberEntityDescription):
    attr: str


NUMBERS = (
    SyncNumberDescription(key="brightness", attr="brightness", native_min_value=0, native_max_value=100,
                          native_step=1, native_unit_of_measurement=PERCENTAGE, mode=NumberMode.SLIDER),
    SyncNumberDescription(key="smoothing", attr="smoothing", native_min_value=0.05, native_max_value=1,
                          native_step=0.05, mode=NumberMode.SLIDER, entity_category=EntityCategory.CONFIG),
    SyncNumberDescription(key="snap", attr="snap", native_min_value=10, native_max_value=255,
                          native_step=5, mode=NumberMode.SLIDER, entity_category=EntityCategory.CONFIG),
)


async def async_setup_entry(hass, entry, async_add_entities) -> None:  # noqa: ANN001
    async_add_entities(SyncNumber(entry, d) for d in NUMBERS)


class SyncNumber(SyncBoxEntity, RestoreNumber):
    entity_description: SyncNumberDescription

    def __init__(self, entry, description: SyncNumberDescription) -> None:  # noqa: ANN001
        super().__init__(entry, description.key)
        self.entity_description = description

    async def async_added_to_hass(self) -> None:
        await super().async_added_to_hass()
        if (last := await self.async_get_last_number_data()) and last.native_value is not None:
            setattr(self.engine, self.entity_description.attr, float(last.native_value))

    @property
    def native_value(self) -> float:
        return getattr(self.engine, self.entity_description.attr)

    async def async_set_native_value(self, value: float) -> None:
        setattr(self.engine, self.entity_description.attr, float(value))
        self.async_write_ha_state()
