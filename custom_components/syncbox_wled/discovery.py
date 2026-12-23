"""Resolve the same controller names for the room card and output wizard."""
from homeassistant.helpers import device_registry as dr


def wled_names(hass) -> dict[str, str]:
    devices = dr.async_get(hass)
    names = {}
    for entry in hass.config_entries.async_entries("wled"):
        if host := entry.data.get("host"):
            linked = dr.async_entries_for_config_entry(devices, entry.entry_id)
            names[host] = next((d.name_by_user for d in linked if d.name_by_user), None) or entry.title or host
    return names
