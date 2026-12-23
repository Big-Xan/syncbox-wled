"""One selector per box for configured areas and saved layouts."""
from homeassistant.components.select import SelectEntity
from homeassistant.helpers.restore_state import RestoreEntity
from homeassistant.exceptions import HomeAssistantError

from .entity import SyncBoxEntity
from .room import _layout_lock, _layouts, _notify, commit_room, BACKUPS


async def async_setup_entry(hass, entry, async_add_entities):
    async_add_entities([HueArea(entry)])


class HueArea(SyncBoxEntity, SelectEntity, RestoreEntity):
    _attr_icon = "mdi:television-ambient-light"

    def __init__(self, entry):
        super().__init__(entry, "hue_area")
        self._labels = {}
        for sid in self.engine.presets:
            title = entry.subentries[sid].title
            label = title + " (Hue)" if title.endswith(" · CUSTOM") else title
            base = label
            i = 1
            while label in self._labels.values():
                i += 1
                label = f"{base} ({i})"
            self._labels[sid] = label

    async def async_added_to_hass(self):
        await super().async_added_to_hass()
        last = await self.async_get_last_state()
        previous = self.engine.room.get("area_ref") or (last.attributes.get("area_id") if last else None)
        self.engine.area = previous if previous in self._labels else next(iter(self._labels), None)

    @property
    def options(self):
        return (list(self._labels.values()) or ["Configured outputs"]) + [
            name + " · CUSTOM" for name in self.engine.layout_names]

    @property
    def current_option(self):
        room = self.engine.trial["previous"] if self.engine.trial else self.engine.room
        if (name := room.get("active_copy")) in self.engine.layout_names:
            return name + " · CUSTOM"
        return self._labels.get(self.engine.area, "Configured outputs")

    @property
    def extra_state_attributes(self):
        return {"area_id": self.engine.area}

    async def async_select_option(self, option):
        async with _layout_lock(self.hass, self._entry.entry_id):
            engine = self.engine
            if engine.trial:
                raise HomeAssistantError("Finish the layout trial first.")
            layouts = await _layouts(self.hass, self._entry.entry_id).async_load() or {}
            if option.endswith(" · CUSTOM"):
                name = option.removesuffix(" · CUSTOM")
                if name not in layouts or name in BACKUPS:
                    raise HomeAssistantError("Choose an existing layout.")
                room = {**layouts[name], "active_copy": name}
            elif option == self.current_option:
                return  # already here; keep the placements
            else:
                sid = next((k for k,v in self._labels.items() if v == option), None)
                room = {k:v for k,v in engine.room.items()
                        if k not in ("active_copy", "area_ref", "area_config", "levels")}
                room.update(objects=[], pause_unplaced=False)
                if sid:
                    room["area_ref"] = sid
            try:
                await commit_room(self.hass, self._entry, room, layouts)
            except ValueError as err:
                raise HomeAssistantError(str(err)) from err
            _notify(engine, layouts)
            self.async_write_ha_state()
