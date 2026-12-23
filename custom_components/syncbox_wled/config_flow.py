"""Config flow: pick the WLED target, then describe the LED loop."""
from __future__ import annotations

from ipaddress import IPv4Address
from typing import Any

import voluptuous as vol

from homeassistant.config_entries import (
    ConfigEntry, ConfigFlow, ConfigFlowResult, ConfigSubentryFlow, OptionsFlow, SubentryFlowResult,
)
from homeassistant.core import callback
from homeassistant.helpers.aiohttp_client import async_get_clientsession
from homeassistant.helpers import selector

from .const import (
    CONF_BOX_IP, CONF_DIRECTION, CONF_HOST, CONF_LED_COUNT, CONF_OFFSET, CONF_SIDE_1, CONF_SIDE_2, CONF_SIDE_3,
    CONF_ENTITIES, CONF_FOLLOW_BOX, CONF_HUE_APP_KEY, CONF_HUE_CLIENT_KEY, CONF_HUE_CONFIG, CONF_HUE_HOST, CONF_HUE_OVERRIDES,
    CONF_MODE, CONF_RATE, CONF_REGION, CONF_RESTORE, CONF_SEGMENTS, CONF_SIDE_4, CONF_START_CORNER, CONF_TRANSITION,
    DOMAIN, SUB_HUE, SUB_LIGHT, SUB_TWINKLY, SUB_WLED, CONF_MIRROR, CONF_TREE_HEIGHT, CONF_TREE_MAPPING,
)
from .discovery import wled_names
from .regions import REGION_PRESETS, LayoutError, parse_segments, region_cells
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


async def _twinkly_info(hass, host: str) -> dict | None:  # noqa: ANN001
    from .twinkly_output import TwinklyApi, TwinklyError
    import aiohttp, asyncio
    try:
        return await TwinklyApi(async_get_clientsession(hass), host).gestalt()
    except (TwinklyError, aiohttp.ClientError, asyncio.TimeoutError, ValueError):
        return None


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


def _region_selector() -> selector.SelectSelector:
    return selector.SelectSelector(selector.SelectSelectorConfig(
        options=list(REGION_PRESETS), custom_value=True, translation_key="region"))


def _box_error(ip: str, others: list) -> str | None:
    if ip:
        try:
            IPv4Address(ip)
        except ValueError:
            return "bad_ip"
    if any(not e.options.get(CONF_BOX_IP) for e in others):
        return "pin_first"
    if others and not ip:
        return "ip_required"
    if any(e.options.get(CONF_BOX_IP) == ip for e in others):
        return "duplicate_ip"
    return None


def _ip_field(entries):
    heard = sorted({s["ip"] for e in entries if (engine := getattr(e, "runtime_data", None))
                    for s in engine.sources.describe(0)})
    return selector.SelectSelector(selector.SelectSelectorConfig(options=heard, custom_value=True))


class SyncBoxConfigFlow(ConfigFlow, domain=DOMAIN):
    VERSION = 2

    async def async_step_user(self, user_input: dict[str, Any] | None = None) -> ConfigFlowResult:
        entries = self.hass.config_entries.async_entries(DOMAIN)
        errors = {}
        if user_input is not None:
            ip = user_input.get(CONF_BOX_IP, "").strip()
            if error := _box_error(ip, entries):
                errors[CONF_BOX_IP] = error
            else:
                title = user_input.get("name", "").strip() or (f"Sync Box {ip}" if ip else "Sync Box")
                return self.async_create_entry(title=title, data={}, options={CONF_BOX_IP: ip} if ip else {})
        elif any(not e.options.get(CONF_BOX_IP) for e in entries):
            errors["base"] = "pin_first"
        return self.async_show_form(step_id="user", errors=errors, data_schema=vol.Schema({
            vol.Optional("name"): str,
            vol.Optional(CONF_BOX_IP): _ip_field(entries),
        }))

    @staticmethod
    @callback
    def async_get_options_flow(config_entry: ConfigEntry) -> SyncBoxOptionsFlow:
        return SyncBoxOptionsFlow()

    @classmethod
    @callback
    def async_get_supported_subentry_types(cls, config_entry: ConfigEntry) -> dict[str, type[ConfigSubentryFlow]]:
        return {SUB_WLED: WledSubentryFlow, SUB_HUE: HueSubentryFlow, SUB_LIGHT: LightSubentryFlow,
                SUB_TWINKLY: TwinklySubentryFlow}


class SyncBoxOptionsFlow(OptionsFlow):
    """Choose which box to follow when more than one broadcasts on the network."""

    async def async_step_init(self, user_input: dict[str, Any] | None = None) -> ConfigFlowResult:
        errors: dict[str, str] = {}
        if user_input is not None:
            ip = (user_input.get(CONF_BOX_IP) or "").strip()
            others = [e for e in self.hass.config_entries.async_entries(DOMAIN)
                      if e.entry_id != self.config_entry.entry_id]
            if error := _box_error(ip, others):
                errors[CONF_BOX_IP] = error
            else:
                from homeassistant.helpers import entity_registry as er
                registry = er.async_get(self.hass)
                options = {CONF_BOX_IP: ip} if ip else {}
                if ip and user_input.get(CONF_FOLLOW_BOX):
                    options[CONF_FOLLOW_BOX] = True
                for key in ("tv_sync", "tv_brightness"):
                    if source := user_input.get(key):
                        entity = registry.async_get(source)
                        if entity and entity.platform == DOMAIN or any(
                            source in sub.data.get(CONF_ENTITIES, [])
                            for sub in self.config_entry.subentries.values() if sub.subentry_type == SUB_LIGHT
                        ):
                            errors[key] = "feedback"
                        else:
                            options[key] = source
                if not errors:
                    return self.async_create_entry(data=options)
        current = (user_input or self.config_entry.options).get(CONF_BOX_IP)
        return self.async_show_form(step_id="init", errors=errors, data_schema=vol.Schema({
            vol.Optional(CONF_BOX_IP, description={"suggested_value": current}): _ip_field([self.config_entry]),
            vol.Optional(CONF_FOLLOW_BOX, default=bool((user_input or self.config_entry.options).get(CONF_FOLLOW_BOX))): bool,
            **{
                vol.Optional(key, description={"suggested_value": (user_input or self.config_entry.options).get(key)}):
                    selector.EntitySelector(selector.EntitySelectorConfig(domain=domains))
                for key, domains in (("tv_sync", ["light", "switch", "binary_sensor", "input_boolean"]),
                                     ("tv_brightness", ["light", "number", "input_number", "sensor"]))
            },
        }))


class _OutputFlow(ConfigSubentryFlow):
    def _finish(self, title: str, data: dict[str, Any]) -> SubentryFlowResult:
        if self.source == "reconfigure":
            sub = self._get_reconfigure_subentry()
            if sub.subentry_type == SUB_HUE and sub.data[CONF_HUE_CONFIG] != data[CONF_HUE_CONFIG]:
                return self.async_update_and_abort(self._get_entry(), sub, title=title, data=data)
            return self.async_update_and_abort(self._get_entry(), sub, data=data)
        return self.async_create_entry(title=title, data=data)

    @property
    def _current(self) -> dict[str, Any]:
        return dict(self._get_reconfigure_subentry().data) if self.source == "reconfigure" else {}


class WledSubentryFlow(_OutputFlow):
    def __init__(self) -> None:
        self._data: dict[str, Any] = {}
        self._name = ""

    async def async_step_reconfigure(self, user_input=None) -> SubentryFlowResult:  # noqa: ANN001
        return await self.async_step_user(user_input)

    async def async_step_user(self, user_input: dict[str, Any] | None = None) -> SubentryFlowResult:
        errors: dict[str, str] = {}
        cur = self._current
        names = wled_names(self.hass)
        # HA shows the raw value in the collapsed custom-value selector.
        # Only pass the friendly value through the form, never persist it.
        display = {ip: f"{ip} ({name})" if name != ip else ip for ip, name in names.items()}
        hosts = {value: ip for ip, value in display.items()}
        known = [selector.SelectOptionDict(value=display[ip], label=f"{name} ({ip})" if name != ip else ip)
                 for ip, name in names.items()]
        current = (user_input or cur).get(CONF_HOST, vol.UNDEFINED)
        if user_input is not None:
            host = hosts.get(current.strip(), current.strip())
            info = await _wled_info(self.hass, host)
            if not info:
                errors["base"] = "cannot_connect"
            else:
                count = int(info.get("leds", {}).get("count", 0))
                self._name = names.get(host) or info.get("name") or host
                self._data = {**_split_sides(count), **cur, CONF_HOST: host, CONF_LED_COUNT: count,
                              CONF_MODE: user_input[CONF_MODE]}
                return await (self.async_step_segments() if user_input[CONF_MODE] == "segments"
                              else self.async_step_loop())
        host_sel = (selector.SelectSelector(selector.SelectSelectorConfig(options=known, custom_value=True))
                    if known else str)
        return self.async_show_form(step_id="user", errors=errors, data_schema=vol.Schema({
            vol.Required(CONF_HOST, default=display.get(current, current)): host_sel,
            vol.Required(CONF_MODE, default=cur.get(CONF_MODE, "loop")): selector.SelectSelector(
                selector.SelectSelectorConfig(options=["loop", "segments"], translation_key="mode")),
        }))

    def _controller(self) -> str:
        host = self._data[CONF_HOST]
        return f"{host} ({self._name})" if self._name and self._name != host else host

    async def async_step_loop(self, user_input: dict[str, Any] | None = None) -> SubentryFlowResult:
        errors: dict[str, str] = {}
        if user_input is not None:
            errors = _check(user_input, self._data[CONF_LED_COUNT])
            if not errors:
                return self._finish(self._name, {**self._data, **user_input})
        return self.async_show_form(step_id="loop", data_schema=_layout_schema(user_input or self._data),
                                    errors=errors, description_placeholders={"controller": self._controller(), "leds": str(self._data[CONF_LED_COUNT])})

    async def async_step_segments(self, user_input: dict[str, Any] | None = None) -> SubentryFlowResult:
        errors: dict[str, str] = {}
        placeholders = {"controller": self._controller(), "leds": str(self._data[CONF_LED_COUNT]), "error": ""}
        if user_input is not None:
            try:
                parse_segments(user_input[CONF_SEGMENTS], self._data[CONF_LED_COUNT])
            except LayoutError as err:
                errors["base"] = "bad_segments"
                placeholders["error"] = str(err)
            else:
                return self._finish(self._name, {**self._data, **user_input})
        count = self._data[CONF_LED_COUNT]
        example = ("0-49 left B>T\n50-149 top L>R\n150-199 right T>B\n200-299 bottom R>L"
                   if count == 300 else f"0-{count - 1} top L>R")
        default = (user_input or {}).get(CONF_SEGMENTS) or self._data.get(CONF_SEGMENTS) or example
        return self.async_show_form(step_id="segments", errors=errors, description_placeholders=placeholders,
                                    data_schema=vol.Schema({vol.Required(CONF_SEGMENTS, default=default):
                                                            selector.TextSelector(selector.TextSelectorConfig(multiline=True))}))


class HueSubentryFlow(_OutputFlow):
    def __init__(self) -> None:
        self._hue: dict[str, Any] = {}

    async def async_step_reconfigure(self, user_input=None) -> SubentryFlowResult:  # noqa: ANN001
        return await self.async_step_user(user_input)

    async def async_step_user(self, user_input: dict[str, Any] | None = None) -> SubentryFlowResult:
        """Bridge address; pair with the link button unless keys are given or already known."""
        cur = self._current
        errors: dict[str, str] = {}
        if user_input is not None:
            host = user_input[CONF_HUE_HOST].strip()
            known = next((s.data for s in self._get_entry().subentries.values()
                          if s.subentry_type == SUB_HUE and s.data.get(CONF_HUE_HOST) == host), None)
            if user_input.get(CONF_HUE_APP_KEY) and user_input.get(CONF_HUE_CLIENT_KEY):
                keys, err = {CONF_HUE_APP_KEY: user_input[CONF_HUE_APP_KEY].strip(),
                             CONF_HUE_CLIENT_KEY: user_input[CONF_HUE_CLIENT_KEY].strip()}, None
                if await _hue_areas(self.hass, host, keys[CONF_HUE_APP_KEY]) is None:
                    keys, err = None, "hue_bad_key"
            elif known:
                keys, err = {k: known[k] for k in (CONF_HUE_APP_KEY, CONF_HUE_CLIENT_KEY)}, None
            else:
                keys, err = await _hue_pair(self.hass, host)
            if err:
                errors["base"] = err
            else:
                self._hue = {CONF_HUE_HOST: host, **keys}
                return await self.async_step_area()
        default = cur.get(CONF_HUE_HOST) or next(
            (e.data.get("host") for e in self.hass.config_entries.async_entries("hue") if e.data.get("host")), "")
        return self.async_show_form(step_id="user", errors=errors, data_schema=vol.Schema({
            vol.Required(CONF_HUE_HOST, default=default): str,
            vol.Optional(CONF_HUE_APP_KEY): str,
            vol.Optional(CONF_HUE_CLIENT_KEY): str}))

    async def async_step_area(self, user_input: dict[str, Any] | None = None) -> SubentryFlowResult:
        areas = await _hue_areas(self.hass, self._hue[CONF_HUE_HOST], self._hue[CONF_HUE_APP_KEY])
        if not areas:
            return self.async_abort(reason="hue_no_areas")
        errors: dict[str, str] = {}
        if user_input is not None:
            try:
                for line in (user_input.get(CONF_HUE_OVERRIDES) or "").splitlines():
                    line = line.split("#", 1)[0].strip()
                    if line:
                        ch, _, region = line.partition("=")
                        int(ch)
                        region_cells(region, 6, 4)
            except (ValueError, LayoutError):
                errors["base"] = "bad_overrides"
            else:
                data = {**self._hue, **user_input}
                area = data[CONF_HUE_CONFIG]
                entry = self._get_entry()
                current = self._get_reconfigure_subentry() if self.source == "reconfigure" else None
                if area not in areas:
                    errors["base"] = "area_missing"
                elif any(s != current and s.subentry_type == SUB_HUE and s.data[CONF_HUE_CONFIG] == area
                         for s in entry.subentries.values()):
                    errors["base"] = "duplicate_area"
                else:
                    self._title = f"Hue {areas[area]}"
                    self._preset = dict(self._current.get("preset", {}))
                    self._targets = [s for s in entry.subentries.values() if s.subentry_type != SUB_HUE]
                    customize = data.pop("customize", False)
                    self._hue = data
                    if customize and self._targets:
                        return await self.async_step_preset()
                    return self._finish(self._title, {**data, "preset": self._preset})
        cur = self._current
        opts = [selector.SelectOptionDict(value=k, label=v) for k, v in areas.items()]
        return self.async_show_form(step_id="area", errors=errors, data_schema=vol.Schema({
            vol.Required(CONF_HUE_CONFIG, default=cur.get(CONF_HUE_CONFIG, opts[0]["value"])):
                selector.SelectSelector(selector.SelectSelectorConfig(options=opts)),
            vol.Optional(CONF_HUE_OVERRIDES, default=cur.get(CONF_HUE_OVERRIDES, "")):
                selector.TextSelector(selector.TextSelectorConfig(multiline=True)),
            vol.Optional("customize", default=False): bool,
        }))

    async def async_step_preset(self, user_input=None) -> SubentryFlowResult:
        if user_input is not None:
            sid = self._targets.pop(0).subentry_id
            self._preset[sid] = int(user_input["level"]) if user_input["include"] else 0
            if not self._targets:
                return self._finish(self._title, {**self._hue, "preset": self._preset})
        target = self._targets[0]
        level = self._preset.get(target.subentry_id, 100)
        return self.async_show_form(step_id="preset", description_placeholders={
            "area": self._title, "output": target.title, "remaining": str(len(self._targets)),
        }, data_schema=vol.Schema({
            vol.Required("include", default=level > 0): bool,
            vol.Required("level", default=level or 100): selector.NumberSelector(
                selector.NumberSelectorConfig(min=1, max=100, step=1, unit_of_measurement="%")),
        }))


class LightSubentryFlow(_OutputFlow):
    async def async_step_reconfigure(self, user_input=None) -> SubentryFlowResult:  # noqa: ANN001
        return await self.async_step_user(user_input)

    async def async_step_user(self, user_input: dict[str, Any] | None = None) -> SubentryFlowResult:
        errors: dict[str, str] = {}
        if user_input is not None:
            try:
                region_cells(user_input[CONF_REGION], 6, 4)
            except LayoutError:
                errors["base"] = "bad_region"
            else:
                names = []
                for eid in user_input[CONF_ENTITIES]:
                    st = self.hass.states.get(eid)
                    names.append(st.name if st else eid)
                return self._finish(f"{', '.join(names)} ({user_input[CONF_REGION]})", user_input)
        cur = user_input or self._current
        return self.async_show_form(step_id="user", errors=errors, data_schema=vol.Schema({
            vol.Required(CONF_ENTITIES, default=cur.get(CONF_ENTITIES, [])): selector.EntitySelector(
                selector.EntitySelectorConfig(domain="light", multiple=True, include_entities=[
                    st.entity_id for st in self.hass.states.async_all("light")
                    if set(st.attributes.get("supported_color_modes") or []) & {"hs", "xy", "rgb", "rgbw", "rgbww"}]
                    + list(cur.get(CONF_ENTITIES, [])))),
            vol.Required(CONF_REGION, default=cur.get(CONF_REGION, "all")): _region_selector(),
            vol.Required(CONF_RATE, default=cur.get(CONF_RATE, 2)): selector.NumberSelector(
                selector.NumberSelectorConfig(min=0.5, max=10, step=0.5, unit_of_measurement="Hz",
                                              mode=selector.NumberSelectorMode.SLIDER)),
            vol.Required(CONF_TRANSITION, default=cur.get(CONF_TRANSITION, 0.5)): selector.NumberSelector(
                selector.NumberSelectorConfig(min=0, max=3, step=0.1, unit_of_measurement="s",
                                              mode=selector.NumberSelectorMode.SLIDER)),
            vol.Required(CONF_RESTORE, default=cur.get(CONF_RESTORE, True)): bool,
        }))


class TwinklySubentryFlow(_OutputFlow):
    async def async_step_reconfigure(self, user_input=None) -> SubentryFlowResult:  # noqa: ANN001
        return await self.async_step_user(user_input)

    async def async_step_user(self, user_input: dict[str, Any] | None = None) -> SubentryFlowResult:
        errors: dict[str, str] = {}
        if user_input is not None:
            host = user_input[CONF_HOST].strip()
            info = await _twinkly_info(self.hass, host)
            if not info:
                errors["base"] = "cannot_connect"
            else:
                return self._finish(info.get("device_name") or host, {**user_input, CONF_HOST: host})
        cur = user_input or self._current
        known = [e.data["host"] for e in self.hass.config_entries.async_entries("twinkly") if e.data.get("host")]
        return self.async_show_form(step_id="user", errors=errors, data_schema=vol.Schema({
            vol.Required(CONF_HOST, default=cur.get(CONF_HOST, known[0] if known else "")): str,
            vol.Required(CONF_TREE_MAPPING, default=cur.get(CONF_TREE_MAPPING, "side")): selector.SelectSelector(
                selector.SelectSelectorConfig(options=["side", "light", "screen", "room"], translation_key="tree_mapping")),
            vol.Required(CONF_MIRROR, default=cur.get(CONF_MIRROR, False)): bool,
            vol.Required(CONF_TREE_HEIGHT, default=cur.get(CONF_TREE_HEIGHT, 2.3)): selector.NumberSelector(
                selector.NumberSelectorConfig(min=0.3, max=5, step=0.1, unit_of_measurement="m",
                                              mode=selector.NumberSelectorMode.BOX)),
        }))
