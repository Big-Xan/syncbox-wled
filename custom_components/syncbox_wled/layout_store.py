"""One file per box: the live room, saved presets and recovery copies, changed together or not at all."""
from __future__ import annotations

import hashlib
import json
from uuid import uuid4

from homeassistant.exceptions import HomeAssistantError
from homeassistant.helpers.storage import Store
from homeassistant.util import dt as dt_util

from .const import DOMAIN

DEFAULT_ROOM = {"width": 5.0, "depth": 4.0, "height": 2.5, "objects": [], "pause_unplaced": False, "preserve_segments": True}
FIRST = "first"  # the room before the first change, kept for good
BACKUP_TITLES = {FIRST: "Before first edit"}
PREVIOUS_TITLE = "Previous live layout"
KEEP_PREVIOUS = 5


class LayoutStorageError(HomeAssistantError):
    """The change did not reach storage. Nothing else has been touched."""


def _store(hass, entry_id: str) -> Store:
    return Store(hass, 1, f"{DOMAIN}.rooms.{entry_id}")


async def async_load_state(hass, entry_id: str) -> dict:
    """{live, live_version, presets, library_version, backups: [{id, saved, room}]}, newest backup first."""
    if state := await _store(hass, entry_id).async_load():
        return state
    # Up to 0.6.4b8 the room and the presets had a file each. They are read but never changed,
    # so an older version of the integration still finds them.
    live = await Store(hass, 1, f"{DOMAIN}.room.{entry_id}").async_load()
    presets = await Store(hass, 1, f"{DOMAIN}.layouts.{entry_id}").async_load() or {}
    return _from_legacy(live, presets)


def _from_legacy(live: dict | None, presets: dict) -> dict:
    # Derived from the content, so it stays the same until the first change writes the new file.
    version = hashlib.sha256(json.dumps([live, presets], sort_keys=True).encode()).hexdigest()
    presets = dict(presets)
    # Older versions reserved this one name for themselves. Every other name belongs to the user.
    first = presets.pop(BACKUP_TITLES[FIRST], None)
    live = dict(live or {**DEFAULT_ROOM, "objects": []})
    if (name := live.get("active_copy")) and (name not in presets or not same_plan(live, presets[name])):
        del live["active_copy"]
    return {"live": live, "live_version": version, "presets": presets, "library_version": version,
            "backups": [{"id": FIRST, "saved": None, "room": first}] if first else []}


async def async_save_state(hass, entry_id: str, state: dict) -> None:
    """Write everything in one go and prove it arrived: Store logs a failed write without raising."""
    state["write"] = uuid4().hex
    try:
        await _store(hass, entry_id).async_save(state)
        stored = await _store(hass, entry_id).async_load()
    except Exception as err:
        raise LayoutStorageError("Home Assistant could not save the change. Check its free disk space and log.") from err
    if not stored or stored.get("write") != state["write"]:
        raise LayoutStorageError("Home Assistant could not save the change. Check its free disk space and log.")


def new_version() -> str:
    return uuid4().hex


def _plan(room: dict) -> dict:
    """What a layout does, without the labels that vary between its copies."""
    return {k: v for k, v in room.items() if k not in ("active_copy", "tags")}


def same_plan(a: dict, b: dict) -> bool:
    return _plan(a) == _plan(b)


def replace_live(state: dict, room: dict, previous: dict) -> None:
    """Make ``room`` live. ``previous`` is kept unless another copy of it exists."""
    backups = state["backups"]
    previous = {k: v for k, v in previous.items() if k != "active_copy"}
    if not any(b["id"] == FIRST for b in backups):
        backups.append({"id": FIRST, "saved": dt_util.utcnow().isoformat(), "room": previous})
    elif not any(same_plan(previous, r) for r in (room, *state["presets"].values(), *(b["room"] for b in backups))):
        backups.insert(0, {"id": uuid4().hex, "saved": dt_util.utcnow().isoformat(), "room": previous})
        rotating = [b for b in backups if b["id"] != FIRST]
        if len(rotating) > KEEP_PREVIOUS:
            # Rooms with nothing placed go first. Switching between Hue areas creates those.
            backups.remove(next((b for b in reversed(rotating[1:]) if not b["room"].get("objects")), rotating[-1]))
    if not same_plan(state["live"], room):
        state["live_version"] = new_version()
    state["live"] = room


def describe(state: dict) -> dict:
    """The lists and versions every card response carries."""
    return {
        "layouts": list(state["presets"]),
        "tags": {name: plan.get("tags", []) for name, plan in state["presets"].items()},
        "backups": [{"id": b["id"], "title": BACKUP_TITLES.get(b["id"], PREVIOUS_TITLE), "saved": b["saved"]}
                    for b in state["backups"]],
        "revision": state["library_version"], "live_revision": state["live_version"],
    }
