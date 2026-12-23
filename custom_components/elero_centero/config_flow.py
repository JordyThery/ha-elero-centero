"""Config flow: connect to the hub, name the shutters, options."""

from __future__ import annotations

from collections.abc import Mapping
from typing import Any

import voluptuous as vol
from homeassistant.config_entries import ConfigEntry, ConfigEntryState, ConfigFlow, ConfigFlowResult, OptionsFlow
from homeassistant.const import CONF_HOST, CONF_PASSWORD, CONF_USERNAME
from homeassistant.core import HomeAssistant, callback
from homeassistant.helpers import selector
from homeassistant.helpers.aiohttp_client import async_get_clientsession

from .api import CenteroAuthError, CenteroClient, CenteroError
from .const import (
    CONF_ASSUME_AFTER,
    CONF_NAMES,
    CONF_SCAN_INTERVAL,
    CONF_SHADOW,
    DEFAULT_ASSUME_AFTER,
    DEFAULT_SCAN_INTERVAL,
    DEFAULT_USERNAME,
    DOMAIN,
    MAX_ASSUME_AFTER,
    MAX_SCAN_INTERVAL,
    MIN_ASSUME_AFTER,
    MIN_SCAN_INTERVAL,
)
from .model import Shutter

_PASSWORD = selector.TextSelector(selector.TextSelectorConfig(type="password", autocomplete="current-password"))


def _connection_schema(defaults: Mapping[str, Any]) -> vol.Schema:
    return vol.Schema(
        {
            vol.Required(CONF_HOST, default=defaults.get(CONF_HOST, "")): str,
            vol.Optional(CONF_USERNAME, default=defaults.get(CONF_USERNAME, DEFAULT_USERNAME)): str,
            vol.Optional(CONF_PASSWORD, default=""): _PASSWORD,
        }
    )


def _field(address: str) -> str:
    return f"shutter_{address.lower()}"


def _names_schema(addresses: list[str], names: Mapping[str, str]) -> dict[Any, Any]:
    return {
        vol.Optional(_field(address), description={"suggested_value": names.get(address)}): str for address in addresses
    }


def _names_from(user_input: Mapping[str, Any], addresses: list[str]) -> dict[str, str]:
    names = {}
    for address in addresses:
        name = str(user_input.get(_field(address)) or "").strip()
        if name:
            names[address] = name
    return names


async def _read_shutters(hass: HomeAssistant, data: Mapping[str, Any]) -> dict[str, Shutter]:
    client = CenteroClient(
        data[CONF_HOST],
        data.get(CONF_USERNAME, ""),
        data.get(CONF_PASSWORD, ""),
        session=async_get_clientsession(hass),
    )
    return await client.get_shutters()


async def _check(hass: HomeAssistant, data: Mapping[str, Any]) -> tuple[dict[str, Shutter], dict[str, str]]:
    try:
        shutters = await _read_shutters(hass, data)
    except CenteroAuthError:
        return {}, {"base": "invalid_auth"}
    except CenteroError:
        return {}, {"base": "cannot_connect"}
    if not shutters:
        return {}, {"base": "no_shutters"}
    return shutters, {}


class CenteroConfigFlow(ConfigFlow, domain=DOMAIN):
    VERSION = 1

    def __init__(self) -> None:
        self._data: dict[str, Any] = {}
        self._addresses: list[str] = []

    @staticmethod
    @callback
    def async_get_options_flow(config_entry: ConfigEntry) -> OptionsFlow:
        return CenteroOptionsFlow()

    async def async_step_user(self, user_input: dict[str, Any] | None = None) -> ConfigFlowResult:
        errors: dict[str, str] = {}
        if user_input is not None:
            user_input[CONF_HOST] = user_input[CONF_HOST].strip()
            await self.async_set_unique_id(user_input[CONF_HOST].lower())
            self._abort_if_unique_id_configured()
            self._async_abort_entries_match({CONF_HOST: user_input[CONF_HOST]})
            shutters, errors = await _check(self.hass, user_input)
            if not errors:
                self._data = user_input
                self._addresses = sorted(shutters)
                return await self.async_step_names()
        return self.async_show_form(step_id="user", data_schema=_connection_schema(user_input or {}), errors=errors)

    async def async_step_names(self, user_input: dict[str, Any] | None = None) -> ConfigFlowResult:
        if user_input is not None:
            return self.async_create_entry(
                title="Elero Centero Home",
                data=self._data,
                options={
                    CONF_NAMES: _names_from(user_input, self._addresses),
                    CONF_SHADOW: [],
                    CONF_SCAN_INTERVAL: DEFAULT_SCAN_INTERVAL,
                    CONF_ASSUME_AFTER: DEFAULT_ASSUME_AFTER,
                },
            )
        return self.async_show_form(
            step_id="names",
            data_schema=vol.Schema(_names_schema(self._addresses, {})),
            description_placeholders={"count": str(len(self._addresses))},
        )

    def _save_and_abort(self, entry: ConfigEntry, data: Mapping[str, Any]) -> ConfigFlowResult:
        """Save the connection and make sure the entry starts again.

        The entry's update listener reloads it, but only when something changed and the entry is loaded. Without a
        reload, the same password entered again, or any password after a failed start, leaves the covers unavailable.
        """
        reload = data == entry.data or entry.state is not ConfigEntryState.LOADED
        result = self.async_update_and_abort(entry, data=data)
        if reload:  # after saving: the reload starts at once
            self.hass.config_entries.async_schedule_reload(entry.entry_id)
        return result

    async def async_step_reauth(self, entry_data: Mapping[str, Any]) -> ConfigFlowResult:
        return await self.async_step_reauth_confirm()

    async def async_step_reauth_confirm(self, user_input: dict[str, Any] | None = None) -> ConfigFlowResult:
        entry = self._get_reauth_entry()
        errors: dict[str, str] = {}
        if user_input is not None:
            data = {**entry.data, **user_input}
            _, errors = await _check(self.hass, data)
            if not errors:
                return self._save_and_abort(entry, data)
        return self.async_show_form(
            step_id="reauth_confirm",
            data_schema=vol.Schema(
                {
                    vol.Optional(CONF_USERNAME, default=entry.data.get(CONF_USERNAME, DEFAULT_USERNAME)): str,
                    vol.Optional(CONF_PASSWORD, default=""): _PASSWORD,
                }
            ),
            errors=errors,
        )

    async def async_step_reconfigure(self, user_input: dict[str, Any] | None = None) -> ConfigFlowResult:
        entry = self._get_reconfigure_entry()
        errors: dict[str, str] = {}
        if user_input is not None:
            user_input[CONF_HOST] = user_input[CONF_HOST].strip()
            if not user_input.get(CONF_PASSWORD):  # an empty field keeps the stored password
                user_input[CONF_PASSWORD] = entry.data.get(CONF_PASSWORD, "")
            # The entry keeps its unique ID (the first address), so the shutters keep their entities and devices.
            # A new address must not belong to another hub that's already set up.
            host = user_input[CONF_HOST].lower()
            if any(
                other.entry_id != entry.entry_id
                and (other.unique_id == host or str(other.data.get(CONF_HOST, "")).lower() == host)
                for other in self._async_current_entries(include_ignore=False)
            ):
                return self.async_abort(reason="already_configured")
            _, errors = await _check(self.hass, user_input)
            if not errors:
                return self._save_and_abort(entry, user_input)
        return self.async_show_form(
            step_id="reconfigure",
            data_schema=_connection_schema(user_input or entry.data),
            errors=errors,
        )


class CenteroOptionsFlow(OptionsFlow):
    async def async_step_init(self, user_input: dict[str, Any] | None = None) -> ConfigFlowResult:
        coordinator = getattr(self.config_entry, "runtime_data", None)
        known = set(self.config_entry.options.get(CONF_NAMES, {})) | set(self.config_entry.options.get(CONF_SHADOW, []))
        if coordinator is not None and coordinator.data:
            known |= set(coordinator.data)
        addresses = sorted(known)
        if user_input is not None:
            return self.async_create_entry(
                data={
                    CONF_NAMES: _names_from(user_input, addresses),
                    CONF_SHADOW: sorted(a for a in user_input.get(CONF_SHADOW, []) if a in addresses),
                    CONF_SCAN_INTERVAL: int(user_input[CONF_SCAN_INTERVAL]),
                    CONF_ASSUME_AFTER: int(user_input[CONF_ASSUME_AFTER]),
                }
            )
        names = self.config_entry.options.get(CONF_NAMES, {})
        schema = {
            **_names_schema(addresses, names),
            vol.Optional(CONF_SHADOW, default=self.config_entry.options.get(CONF_SHADOW, [])): selector.SelectSelector(
                selector.SelectSelectorConfig(
                    options=[
                        selector.SelectOptionDict(value=a, label=names.get(a) or f"Shutter {a}") for a in addresses
                    ],
                    multiple=True,
                    mode=selector.SelectSelectorMode.LIST,
                )
            ),
            vol.Required(
                CONF_SCAN_INTERVAL,
                default=self.config_entry.options.get(CONF_SCAN_INTERVAL, DEFAULT_SCAN_INTERVAL),
            ): selector.NumberSelector(
                selector.NumberSelectorConfig(
                    min=MIN_SCAN_INTERVAL,
                    max=MAX_SCAN_INTERVAL,
                    step=1,
                    unit_of_measurement="min",
                    mode=selector.NumberSelectorMode.BOX,
                )
            ),
            vol.Required(
                CONF_ASSUME_AFTER,
                default=self.config_entry.options.get(CONF_ASSUME_AFTER, DEFAULT_ASSUME_AFTER),
            ): selector.NumberSelector(
                selector.NumberSelectorConfig(
                    min=MIN_ASSUME_AFTER,
                    max=MAX_ASSUME_AFTER,
                    step=5,
                    unit_of_measurement="s",
                    mode=selector.NumberSelectorMode.BOX,
                )
            ),
        }
        return self.async_show_form(step_id="init", data_schema=vol.Schema(schema))
