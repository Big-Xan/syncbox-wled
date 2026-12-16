"""Is the sync box currently streaming?"""
from __future__ import annotations

from homeassistant.components.binary_sensor import BinarySensorDeviceClass, BinarySensorEntity

from .entity import SyncBoxEntity


async def async_setup_entry(hass, entry, async_add_entities) -> None:  # noqa: ANN001
    async_add_entities([StreamingSensor(entry, "streaming")])


class StreamingSensor(SyncBoxEntity, BinarySensorEntity):
    _attr_device_class = BinarySensorDeviceClass.RUNNING

    @property
    def is_on(self) -> bool:
        return self.engine.streaming
