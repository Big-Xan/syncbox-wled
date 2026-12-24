"""One file per box: the live room, saved presets and recovery copies, changed together or not at all."""
from __future__ import annotations

import asyncio
import copy
import hashlib
import json
import logging
from uuid import uuid4

from homeassistant.exceptions import HomeAssistantError
from homeassistant.helpers.storage import Store
from homeassistant.util import dt as dt_util

from .const import DOMAIN

_LOGGER = logging.getLogger(__name__)

DEFAULT_ROOM = {"width": 5.0, "depth": 4.0, "height": 2.5, "objects": [], "pause_unplaced": False, "preserve_segments": True}
FIRST = "first"  # the room before the first change, kept for good
BACKUP_TITLES = {FIRST: "Before first edit"}
PREVIOUS_TITLE = "Previous live layout"
KEEP_PREVIOUS = 5
READ_BACK_DELAYS = (0, 0.2, 1)  # s before each attempt to check a write


class LayoutStoreError(HomeAssistantError):
    """Every subclass tells the card, through its code, what is certain about the change."""

    code = "not_saved"


class LayoutStorageError(LayoutStoreError):
    """This change did not reach storage. Nothing else has been touched."""


class LayoutLostError(LayoutStorageError):
    """Nor did the one before it, which nobody could check at the time."""

    code = "lost"


class LayoutUnconfirmedError(LayoutStoreError):
    """The change was handed to storage, and nobody could check whether it arrived."""

    code = "unconfirmed"


class LayoutDamagedError(LayoutStoreError):
    """The stored layouts can't be used as they are. Only the user can decide what happens to them."""

    code = "damaged"


def _store(hass, entry_id: str) -> Store:
    return Store(hass, 1, f"{DOMAIN}.rooms.{entry_id}")


def _marker(hass, entry_id: str) -> Store:
    """Says that the combined file exists, so its loss is not mistaken for an upgrade that has yet to happen."""
    return Store(hass, 1, f"{DOMAIN}.rooms_moved.{entry_id}")


def _notes(hass, entry_id: str) -> dict:
    """What was learned since Home Assistant started.

    combined: the combined file was seen. marked: so was its marker. pending: the write the lights don't follow yet,
    and the live layout that was sent with it.
    """
    return hass.data.setdefault((DOMAIN, "files"), {}).setdefault(
        entry_id, {"combined": False, "marked": False, "pending": None})


def is_pending(hass, entry_id: str, state: dict) -> bool:
    """Whether this is our own unfinished change, with exactly the live layout it was meant to have."""
    pending = _notes(hass, entry_id)["pending"]
    return pending is not None and all(state.get(key) == value for key, value in pending.items())


def settled(hass, entry_id: str) -> None:
    """The lights use what is stored."""
    _notes(hass, entry_id)["pending"] = None


async def _mark_combined(hass, entry_id: str) -> None:
    notes = _notes(hass, entry_id)
    notes["combined"] = True
    if notes["marked"]:
        return
    try:
        if await _marker(hass, entry_id).async_load() is None:
            await _marker(hass, entry_id).async_save({"moved": True})
            if await _marker(hass, entry_id).async_load() is None:
                raise OSError("the marker was not stored")
        notes["marked"] = True
    except Exception:  # noqa: BLE001 - the layouts themselves are safe; the next read or write tries again
        _LOGGER.warning("Could not note that the layouts of %s have moved", entry_id, exc_info=True)


def _damaged(entry_id: str, problem: str) -> LayoutDamagedError:
    return LayoutDamagedError(
        f"The saved layouts of this box are {problem}. Nothing was changed. Restore the file "
        f".storage/{DOMAIN}.rooms.{entry_id} from a backup, then restart Home Assistant.")


def _is_room(room) -> bool:
    return (isinstance(room, dict) and isinstance(room.get("objects"), list)
            and all(isinstance(o, dict) and isinstance(o.get("output"), str) and o.get("kind") in ("point", "path")
                    for o in room["objects"]))


def _is_state(state) -> bool:
    """Only what the rest of the integration relies on. Presets from older versions may lack newer fields."""
    if not isinstance(state, dict):
        return False
    live, presets, backups = state.get("live"), state.get("presets"), state.get("backups")
    return (_is_room(live) and all(isinstance(live.get(k), (int, float)) for k in ("width", "depth", "height"))
            and all(isinstance(state.get(k), str) and state[k] for k in ("live_version", "library_version"))
            and isinstance(presets, dict) and all(map(_is_room, presets.values()))
            and isinstance(backups, list)
            and all(isinstance(b, dict) and isinstance(b.get("id"), str) and "saved" in b and _is_room(b.get("room"))
                    for b in backups))


async def async_load_state(hass, entry_id: str) -> dict:
    """{live, live_version, presets, library_version, backups: [{id, saved, room}]}, newest backup first."""
    notes, old = _notes(hass, entry_id), None
    try:
        state = await _store(hass, entry_id).async_load()
        if state is None and not notes["combined"] and await _marker(hass, entry_id).async_load() is None:
            # Up to 0.6.4b8 the room and the presets had a file each. They are read but never changed,
            # so an older version of the integration still finds them.
            old = (await Store(hass, 1, f"{DOMAIN}.room.{entry_id}").async_load(),
                   await Store(hass, 1, f"{DOMAIN}.layouts.{entry_id}").async_load() or {})
    except Exception as err:
        raise LayoutStorageError("Home Assistant could not read the saved layouts. Nothing was changed. Check its log.") from err
    if old:
        if notes["pending"]:
            # The very first write could not be checked, and is not there. At most that one change is gone. Say so
            # once, instead of quietly going on with the older files.
            notes["pending"] = None
            raise LayoutLostError("Your last change was not saved. The layouts from before it are unchanged. Try again.")
        return _from_legacy(*old)
    # Also None when Home Assistant found invalid JSON: it renames that file and carries on without it.
    if state is None:
        raise _damaged(entry_id, "missing")
    if not _is_state(state):
        raise _damaged(entry_id, "damaged")
    await _mark_combined(hass, entry_id)
    return state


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
    if hass.is_stopping:  # writes are put off until the very end, too late to check them
        raise LayoutStorageError("Home Assistant is shutting down. Nothing was changed.")
    if not _is_state(state):  # data from an older version; once written, it would be refused as damaged
        raise LayoutStorageError("One of the layouts from an earlier version can't be used. Nothing was changed.")
    state["write"] = uuid4().hex
    notes, problem = _notes(hass, entry_id), None
    # Noted before writing, and until the lights follow: whatever interrupts this, the next read knows what to expect.
    notes["pending"] = copy.deepcopy({key: state[key] for key in ("write", "live_version", "live")})
    try:
        await _store(hass, entry_id).async_save(state)
    except Exception as err:  # noqa: BLE001 - an error doesn't prove that nothing was written; the file does
        problem = err
    for delay in READ_BACK_DELAYS:
        await asyncio.sleep(delay)
        try:
            stored = await _store(hass, entry_id).async_load()
            break
        except Exception as err:  # noqa: BLE001
            problem = err
    else:
        raise LayoutUnconfirmedError("Home Assistant could not check whether the change was saved. See its log.") from problem
    if not isinstance(stored, dict) or stored.get("write") != state["write"]:
        notes["pending"] = None
        if stored is None and notes["combined"]:
            raise _damaged(entry_id, "missing") from problem
        raise LayoutStorageError("Home Assistant could not save the change. Check its free disk space and log.") from problem
    await _mark_combined(hass, entry_id)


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
