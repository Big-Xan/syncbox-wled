"""Sync on/off."""
from __future__ import annotations

import asyncio
from homeassistant.components.switch import SwitchEntity
from homeassistant.helpers.event import async_track_state_change_event
from homeassistant.exceptions import HomeAssistantError
from homeassistant.helpers.restore_state import RestoreEntity

from .entity import OutputEntity, SyncBoxEntity, output_subentries
from .room import finish_trial


async def async_setup_entry(hass, entry, async_add_entities) -> None:  # noqa: ANN001
    master = SyncSwitch(entry, "sync")
    async_add_entities([master, *(TVOption(entry, key, master) for key in master.engine.tv_flags)])
    for sid in output_subentries(entry):
        async_add_entities([OutputSwitch(entry, sid, "enabled")], config_subentry_id=sid)


class SyncSwitch(SyncBoxEntity, SwitchEntity, RestoreEntity):
    """Master switch for every output."""

    async def async_added_to_hass(self) -> None:
        await super().async_added_to_hass()
        if (last := await self.async_get_last_state()) is not None:
            self.engine.enabled = last.state != "off"

        self._lock = asyncio.Lock()
        self.power = self._entry.options.get("tv_sync")
        self.dim = self._entry.options.get("tv_brightness") or self.power
        driven = {eid for o in self.engine.outputs for eid in getattr(o, "entity_ids", [])}
        if self.power in driven:
            self.power = None
        if self.dim in driven:
            self.dim = None
        if sources := {s for s in (self.power, self.dim) if s}:
            self.async_on_remove(async_track_state_change_event(self.hass, list(sources), self._source))
        self.rebalance()

    def rebalance(self, reset=False):
        engine = self.engine
        if reset or not engine.enabled or not engine.tv_flags["follow_brightness"]:
            engine.tv_reference = None
            engine.balance = 1.0
        if not self.dim or not engine.enabled or not engine.tv_flags["follow_brightness"]:
            return
        state = self.hass.states.get(self.dim)
        if not state or state.state in ("off", "unavailable", "unknown"):
            return
        try:
            level = (round(float(state.attributes["brightness"]) * 100 / 255)
                     if state.domain == "light" else float(state.state))
        except (KeyError, ValueError, TypeError, OverflowError):
            return
        if not 0 <= level <= 100:
            return
        if engine.tv_reference is None:
            engine.tv_reference = level
        engine.balance = min(1.0, max(0.0, 1 + (level - engine.tv_reference) / 100))

    async def _source(self, event):
        old, new = event.data["old_state"], event.data["new_state"]
        if not new:
            return
        flags = self.engine.tv_flags
        if new.entity_id == self.power and old:
            if (old.state, new.state) == ("off", "on") and flags["start_with_tv"]:
                await self.async_turn_on()
            elif (old.state, new.state) == ("on", "off") and flags["stop_with_tv"]:
                await self.async_turn_off()
        if new.entity_id == self.dim:
            self.rebalance()
            self.async_write_ha_state()

    @property
    def extra_state_attributes(self):
        return {"reference_percent": self.engine.tv_reference, "scene_percent": round(100*self.engine.balance, 2)}

    @property
    def is_on(self) -> bool:
        return self.engine.enabled

    async def async_turn_on(self, **kwargs) -> None:  # noqa: ANN003
        async with self._lock:
            if not self.engine.enabled:
                self.engine.enabled = True
                self.rebalance(True)
            self.async_write_ha_state()

    async def async_turn_off(self, **kwargs) -> None:
        async with self._lock:
            self.engine.enabled = False
            self.rebalance(True)
            trial = self.engine.trial
            if trial:
                await finish_trial(self.hass, self._entry, trial["token"], False)
            # Standalone tests already release their outputs in finish_trial.
            if not trial or trial["mode"] == "live":
                for o in self.engine.outputs:
                    await o.stop()
            self.async_write_ha_state()


class TVOption(SyncBoxEntity, SwitchEntity, RestoreEntity):
    """Per-entry opt-in controls. Never send a command back to the source."""

    def __init__(self, entry, key, master):
        super().__init__(entry, key)
        self.key, self.master = key, master
        self._attr_icon = "mdi:brightness-6" if key == "follow_brightness" else "mdi:television"

    async def async_added_to_hass(self):
        await super().async_added_to_hass()
        last = await self.async_get_last_state()
        self.engine.tv_flags[self.key] = bool(last and last.state == "on" and self.linked)
        if hasattr(self.master, "dim"):
            self.master.rebalance()

    @property
    def linked(self):
        opts = self._entry.options
        if self.key == "follow_brightness":
            return opts.get("tv_brightness") or (opts.get("tv_sync", "").startswith("light.") and opts.get("tv_sync"))
        return opts.get("tv_sync")

    @property
    def is_on(self):
        return self.engine.tv_flags[self.key]

    async def async_turn_on(self, **kwargs):
        if not self.linked:
            raise HomeAssistantError("Choose the TV light or source under Configure on this sync box first.")
        self._set(True)

    async def async_turn_off(self, **kwargs):
        self._set(False)

    def _set(self, value):
        self.engine.tv_flags[self.key] = value
        if self.key == "follow_brightness":
            self.master.rebalance(True)
            self.master.async_write_ha_state()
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
        attrs = {"placed_in_room": getattr(o, "placed", False), "preset_percent": self.engine.level(o.subentry_id)}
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
