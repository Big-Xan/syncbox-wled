"""Screen colour (average / left / right) and update-rate sensors."""
from __future__ import annotations

from homeassistant.components.sensor import SensorEntity, SensorStateClass
from homeassistant.const import UnitOfFrequency, EntityCategory

from .entity import SyncBoxEntity


async def async_setup_entry(hass, entry, async_add_entities) -> None:  # noqa: ANN001
    async_add_entities([ColourSensor(entry, "average"), ColourSensor(entry, "left"),
                        ColourSensor(entry, "right"), RateSensor(entry, "rate")])


class ColourSensor(SyncBoxEntity, SensorEntity):
    """State = hex colour; attributes carry values ready for light.turn_on."""

    def __init__(self, entry, side: str) -> None:  # noqa: ANN001
        super().__init__(entry, f"colour_{side}")
        self._side = side

    @property
    def native_value(self) -> str | None:
        rgb = self.engine.side_colour(self._side)
        return None if rgb is None else "#%02x%02x%02x" % rgb

    @property
    def extra_state_attributes(self) -> dict:
        rgb = self.engine.side_colour(self._side)
        if rgb is None:
            return {}
        peak = max(rgb)
        norm = [int(v * 255 / peak) for v in rgb] if peak else [255, 255, 255]
        return {"rgb": list(rgb), "rgb_norm": norm, "brightness": max(1, peak)}


class RateSensor(SyncBoxEntity, SensorEntity):
    _attr_native_unit_of_measurement = UnitOfFrequency.HERTZ
    _attr_state_class = SensorStateClass.MEASUREMENT
    _attr_entity_category = EntityCategory.DIAGNOSTIC
    _attr_suggested_display_precision = 1

    @property
    def native_value(self) -> float:
        return self.engine.rate
