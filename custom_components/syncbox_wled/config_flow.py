"""Config flow: pick the WLED target, then describe the LED loop."""
from __future__ import annotations

from typing import Any

import voluptuous as vol

from homeassistant.config_entries import ConfigEntry, ConfigFlow, ConfigFlowResult, OptionsFlow
from homeassistant.core import callback
from homeassistant.helpers.aiohttp_client import async_get_clientsession
from homeassistant.helpers import selector

from .const import (
    CONF_DIRECTION, CONF_HOST, CONF_LED_COUNT, CONF_OFFSET, CONF_SIDE_1, CONF_SIDE_2, CONF_SIDE_3,
    CONF_HUE_APP_KEY, CONF_HUE_CLIENT_KEY, CONF_HUE_CONFIG, CONF_HUE_HOST, CONF_SIDE_4, CONF_START_CORNER,
    DOMAIN,
)
from .layout import CORNERS, DIRECTIONS


async def _wled_info(hass, host: str) -> dict | None:
    try:
        async with async_get_clientsession(hass).get(f"http://{host}/json/info", timeout=5) as r:
            if r.status == 200:
                return await r.json(content_type=None)
    except Exception:  # noqa: BLE001 - any failure means "not a reachable WLED"
        return None
    return None


def _layout_schema(d: dict[str, Any]) -> vol.Schema:
    def num(key, default, mn=0):
        return vol.Required(key, default=d.get(key, default))

    box = selector.NumberSelector(selector.NumberSelectorConfig(min=0, max=4096, mode=selector.NumberSelectorMode.BOX))
    return vol.Schema({
        vol.Required(CONF_START_CORNER, default=d.get(CONF_START_CORNER, "front_right")): selector.SelectSelector(
            selector.SelectSelectorConfig(options=list(CORNERS), translation_key="corner")),
        vol.Required(CONF_DIRECTION, default=d.get(CONF_DIRECTION, "toward_front")): selector.SelectSelector(
            selector.SelectSelectorConfig(options=list(DIRECTIONS), translation_key="direction")),
        num(CONF_SIDE_1, 0): box,
        num(CONF_SIDE_2, 0): box,
        num(CONF_SIDE_3, 0): box,
        num(CONF_SIDE_4, 0): box,
        num(CONF_OFFSET, 0): box,
    })


def _split_sides(led_count: int) -> dict[str, int]:
    """Sensible first guess: a 2:1 rectangle using every LED."""
    long_, short = round(led_count / 6 * 2), round(led_count / 6)
    return {CONF_SIDE_1: long_, CONF_SIDE_2: short, CONF_SIDE_3: long_, CONF_SIDE_4: led_count - 1 - 2 * long_ - short}


def _check(d: dict[str, Any], led_count: int) -> dict[str, str]:
    total = sum(int(d[k]) for k in (CONF_SIDE_1, CONF_SIDE_2, CONF_SIDE_3, CONF_SIDE_4)) + int(d[CONF_OFFSET])
    if any(int(d[k]) < 1 for k in (CONF_SIDE_1, CONF_SIDE_2, CONF_SIDE_3, CONF_SIDE_4)):
        return {"base": "side_too_short"}
    if total >= led_count:
        return {"base": "too_many_leds"}
    return {}


class SyncBoxConfigFlow(ConfigFlow, domain=DOMAIN):
    VERSION = 1

    def __init__(self) -> None:
        self._data: dict[str, Any] = {}

    async def async_step_user(self, user_input: dict[str, Any] | None = None) -> ConfigFlowResult:
        errors: dict[str, str] = {}
        known = [e.data.get("host") for e in self.hass.config_entries.async_entries("wled") if e.data.get("host")]
        if user_input is not None:
            host = user_input[CONF_HOST].strip()
            info = await _wled_info(self.hass, host)
            if not info:
                errors["base"] = "cannot_connect"
            else:
                await self.async_set_unique_id(host)
                self._abort_if_unique_id_configured()
                count = int(info.get("leds", {}).get("count", 0))
                self._data = {CONF_HOST: host, CONF_LED_COUNT: count, "name": info.get("name", host),
                              **_split_sides(count)}
                return await self.async_step_layout()
        host_sel = (selector.SelectSelector(selector.SelectSelectorConfig(options=known, custom_value=True))
                    if known else str)
        return self.async_show_form(
            step_id="user", data_schema=vol.Schema({vol.Required(CONF_HOST): host_sel}), errors=errors)

    async def async_step_layout(self, user_input: dict[str, Any] | None = None) -> ConfigFlowResult:
        errors: dict[str, str] = {}
        if user_input is not None:
            errors = _check(user_input, self._data[CONF_LED_COUNT])
            if not errors:
                data = {**self._data, **user_input}
                return self.async_create_entry(title=f"Sync Box → {data.pop('name')}", data=data)
        return self.async_show_form(
            step_id="layout", data_schema=_layout_schema(user_input or self._data), errors=errors,
            description_placeholders={"leds": str(self._data[CONF_LED_COUNT])})

    @staticmethod
    @callback
    def async_get_options_flow(entry: ConfigEntry) -> OptionsFlow:
        return SyncBoxOptionsFlow()


async def _hue_pair(hass, host: str) -> tuple[dict | None, str | None]:
    """Create a Hue app key + entertainment clientkey. Needs the bridge's link button pressed."""
    try:
        async with async_get_clientsession(hass, verify_ssl=False).post(
                f"https://{host}/api", json={"devicetype": "syncbox_wled#homeassistant", "generateclientkey": True},
                timeout=5) as r:
            res = (await r.json(content_type=None))[0]
    except Exception:  # noqa: BLE001
        return None, "hue_cannot_connect"
    if "success" in res:
        return {CONF_HUE_APP_KEY: res["success"]["username"], CONF_HUE_CLIENT_KEY: res["success"]["clientkey"]}, None
    return None, "hue_link_button" if res.get("error", {}).get("type") == 101 else "hue_cannot_connect"


async def _hue_areas(hass, host: str, app_key: str) -> dict[str, str] | None:
    try:
        async with async_get_clientsession(hass, verify_ssl=False).get(
                f"https://{host}/clip/v2/resource/entertainment_configuration",
                headers={"hue-application-key": app_key}, timeout=5) as r:
            data = await r.json(content_type=None)
        return {c["id"]: c["metadata"]["name"] for c in data["data"]}
    except Exception:  # noqa: BLE001
        return None


class SyncBoxOptionsFlow(OptionsFlow):
    def __init__(self) -> None:
        self._hue: dict[str, Any] = {}

    @property
    def _cfg(self) -> dict[str, Any]:
        return {**self.config_entry.data, **self.config_entry.options}

    async def async_step_init(self, user_input: dict[str, Any] | None = None) -> ConfigFlowResult:
        menu = ["layout", "hue"]
        if self._cfg.get(CONF_HUE_CONFIG):
            menu.append("hue_remove")
        return self.async_show_menu(step_id="init", menu_options=menu)

    async def async_step_layout(self, user_input: dict[str, Any] | None = None) -> ConfigFlowResult:
        cfg = self._cfg
        errors: dict[str, str] = {}
        if user_input is not None:
            errors = _check(user_input, int(cfg[CONF_LED_COUNT]))
            if not errors:
                return self.async_create_entry(data={**self.config_entry.options, **user_input})
        return self.async_show_form(step_id="layout", data_schema=_layout_schema(user_input or cfg), errors=errors,
                                    description_placeholders={"leds": str(cfg[CONF_LED_COUNT])})

    async def async_step_hue(self, user_input: dict[str, Any] | None = None) -> ConfigFlowResult:
        """Bridge address; pair with the link button unless we already have keys for it."""
        cfg = self._cfg
        errors: dict[str, str] = {}
        if user_input is not None:
            host = user_input[CONF_HUE_HOST].strip()
            if user_input.get(CONF_HUE_APP_KEY) and user_input.get(CONF_HUE_CLIENT_KEY):
                keys, err = {CONF_HUE_APP_KEY: user_input[CONF_HUE_APP_KEY].strip(),
                             CONF_HUE_CLIENT_KEY: user_input[CONF_HUE_CLIENT_KEY].strip()}, None
                if await _hue_areas(self.hass, host, keys[CONF_HUE_APP_KEY]) is None:
                    keys, err = None, "hue_bad_key"
            elif cfg.get(CONF_HUE_HOST) == host and cfg.get(CONF_HUE_CLIENT_KEY):
                keys, err = {k: cfg[k] for k in (CONF_HUE_APP_KEY, CONF_HUE_CLIENT_KEY)}, None
            else:
                keys, err = await _hue_pair(self.hass, host)
            if err:
                errors["base"] = err
            else:
                self._hue = {CONF_HUE_HOST: host, **keys}
                return await self.async_step_hue_area()
        default = cfg.get(CONF_HUE_HOST) or next(
            (e.data.get("host") for e in self.hass.config_entries.async_entries("hue") if e.data.get("host")), "")
        return self.async_show_form(step_id="hue", errors=errors, data_schema=vol.Schema(
            {vol.Required(CONF_HUE_HOST, default=default): str,
             vol.Optional(CONF_HUE_APP_KEY): str,
             vol.Optional(CONF_HUE_CLIENT_KEY): str}))

    async def async_step_hue_area(self, user_input: dict[str, Any] | None = None) -> ConfigFlowResult:
        if user_input is not None:
            return self.async_create_entry(data={**self.config_entry.options, **self._hue, **user_input})
        areas = await _hue_areas(self.hass, self._hue[CONF_HUE_HOST], self._hue[CONF_HUE_APP_KEY])
        if not areas:
            return self.async_abort(reason="hue_no_areas")
        opts = [selector.SelectOptionDict(value=k, label=v) for k, v in areas.items()]
        return self.async_show_form(step_id="hue_area", data_schema=vol.Schema({
            vol.Required(CONF_HUE_CONFIG, default=self._cfg.get(CONF_HUE_CONFIG, opts[0]["value"])):
                selector.SelectSelector(selector.SelectSelectorConfig(options=opts))}))

    async def async_step_hue_remove(self, user_input: dict[str, Any] | None = None) -> ConfigFlowResult:
        opts = {k: v for k, v in self.config_entry.options.items()
                if k not in (CONF_HUE_HOST, CONF_HUE_APP_KEY, CONF_HUE_CLIENT_KEY, CONF_HUE_CONFIG)}
        return self.async_create_entry(data=opts)
