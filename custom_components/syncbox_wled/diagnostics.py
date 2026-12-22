"""Diagnostics download: settings, outputs and live engine state (Hue keys redacted)."""
from __future__ import annotations

import time
from typing import Any

from homeassistant.components.diagnostics import async_redact_data
from homeassistant.core import HomeAssistant

from .const import CONF_HUE_APP_KEY, CONF_HUE_CLIENT_KEY

REDACT = {CONF_HUE_APP_KEY, CONF_HUE_CLIENT_KEY}


async def async_get_config_entry_diagnostics(hass: HomeAssistant, entry) -> dict[str, Any]:  # noqa: ANN001
    engine = getattr(entry, "runtime_data", None)
    out: dict[str, Any] = {
        "entry": {"version": entry.version, "data": dict(entry.data), "options": dict(entry.options)},
        "subentries": [
            {"id": s.subentry_id, "type": s.subentry_type, "title": s.title, "data": async_redact_data(dict(s.data), REDACT)}
            for s in entry.subentries.values()
        ],
    }
    if engine is not None:
        f = engine.frame
        out["engine"] = {
            "enabled": engine.enabled, "brightness": engine.brightness, "smoothing": engine.smoothing,
            "snap": engine.snap, "streaming": engine.streaming, "rate_per_s": engine.rate,
            "seconds_since_frame": round(time.monotonic() - engine.last_rx, 1) if engine.last_rx else None,
            "box_ip_setting": engine.sources.box_ip,
            "boxes": engine.sources.describe(time.monotonic()),
            "grid": [f.cols, f.rows] if f else None,
            "room_objects": len((engine.room or {}).get("objects", [])) if getattr(engine, "room", None) else 0,
            "outputs": [
                {"id": o.subentry_id, "type": type(o).__name__, "enabled": o.enabled, "brightness": o.brightness,
                 "placed": o.room is not None, "idle": getattr(o, "idle", False),
                 "active": getattr(o, "active", None), "error": getattr(o, "error", None)}
                for o in engine.outputs
            ],
        }
    return out
