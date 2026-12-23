"""Ask before using a box's new address. The broadcast carries no identity, so only the user can tell."""
from __future__ import annotations

import voluptuous as vol

from homeassistant.components.repairs import RepairsFlow
from homeassistant.config_entries import ConfigEntryState
from homeassistant.core import HomeAssistant, callback
from homeassistant.helpers import issue_registry as ir, selector

from .const import CONF_BOX_IP, DOMAIN


def _issue_id(entry) -> str:  # noqa: ANN001
    return f"box_moved_{entry.entry_id}"


@callback
def clear_suggestion(hass: HomeAssistant, entry) -> None:  # noqa: ANN001
    ir.async_delete_issue(hass, DOMAIN, _issue_id(entry))


@callback
def update_suggestion(hass: HomeAssistant, entry, engine, found: set[str], silent: bool) -> None:  # noqa: ANN001
    """Keep a suggestion open until the box returns or every address in it is taken."""
    taken = {e.options.get(CONF_BOX_IP) for e in hass.config_entries.async_entries(DOMAIN)}
    addresses = (engine.suggested | found) - taken if silent else set()
    if addresses == engine.suggested:
        return
    engine.suggested = addresses
    if not addresses:
        clear_suggestion(hass, entry)
        return
    ir.async_create_issue(
        hass, DOMAIN, _issue_id(entry), is_fixable=True, severity=ir.IssueSeverity.WARNING,
        translation_key="box_moved", translation_placeholders={"name": entry.title}, data={"entry_id": entry.entry_id})


class BoxMovedFlow(RepairsFlow):
    def __init__(self, entry_id: str) -> None:
        self._entry_id = entry_id

    async def async_step_init(self, user_input=None):  # noqa: ANN001, ANN201
        return await self.async_step_confirm()

    async def async_step_confirm(self, user_input=None):  # noqa: ANN001, ANN201
        entry = self.hass.config_entries.async_get_entry(self._entry_id)
        addresses = (sorted(entry.runtime_data.suggested)
                     if entry and entry.state is ConfigEntryState.LOADED else [])
        if not addresses:
            return self.async_abort(reason="gone")
        errors = {}
        if user_input is not None:
            ip = user_input[CONF_BOX_IP]
            taken = {e.options.get(CONF_BOX_IP) for e in self.hass.config_entries.async_entries(DOMAIN)}
            if ip in addresses and ip not in taken:
                self.hass.config_entries.async_update_entry(entry, options={**entry.options, CONF_BOX_IP: ip})
                return self.async_create_entry(data={})
            errors["base"] = "gone"
        return self.async_show_form(
            step_id="confirm", errors=errors, description_placeholders={"name": entry.title},
            data_schema=vol.Schema({vol.Required(CONF_BOX_IP, default=addresses[0]): selector.SelectSelector(
                selector.SelectSelectorConfig(options=addresses))}))


async def async_create_fix_flow(hass: HomeAssistant, issue_id: str, data: dict | None) -> RepairsFlow:
    return BoxMovedFlow(data["entry_id"])
