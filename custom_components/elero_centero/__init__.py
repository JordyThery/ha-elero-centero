"""Elero Centero: Elero roller shutters on an Elero Centero Home hub, over the local network."""

from __future__ import annotations

import re

import homeassistant.helpers.config_validation as cv
import voluptuous as vol
from homeassistant.config_entries import ConfigEntry, ConfigEntryState
from homeassistant.const import CONF_HOST, CONF_PASSWORD, CONF_USERNAME, Platform
from homeassistant.core import HomeAssistant, ServiceCall
from homeassistant.exceptions import ServiceValidationError
from homeassistant.helpers import device_registry as dr
from homeassistant.helpers.aiohttp_client import async_get_clientsession
from homeassistant.helpers.storage import Store
from homeassistant.helpers.typing import ConfigType

from .api import CenteroClient
from .const import ATTR_ACTION_ID, DOMAIN, SERVICE_RUN_ACTION
from .coordinator import CenteroCoordinator

PLATFORMS = [Platform.COVER, Platform.BUTTON]
CONFIG_SCHEMA = cv.config_entry_only_config_schema(DOMAIN)

type CenteroConfigEntry = ConfigEntry[CenteroCoordinator]


def _action_id(value: object) -> str:
    """An action ID as the hub knows it. An unquoted 05 in YAML arrives as the number 5: write it back as 05."""
    if isinstance(value, int) and not isinstance(value, bool):
        value = f"{value:02d}"
    if not isinstance(value, str) or not re.fullmatch(r"[0-9A-Za-z]{1,8}", value):
        raise vol.Invalid("expected an action ID such as 05")
    return value


RUN_ACTION_SCHEMA = vol.Schema(
    {
        vol.Required(ATTR_ACTION_ID): _action_id,
        vol.Optional("config_entry_id"): cv.string,
    }
)


async def async_setup(hass: HomeAssistant, config: ConfigType) -> bool:
    async def _run_action(call: ServiceCall) -> None:
        entries = [
            entry
            for entry in hass.config_entries.async_entries(DOMAIN)
            if entry.state is ConfigEntryState.LOADED and call.data.get("config_entry_id") in (None, entry.entry_id)
        ]
        if not entries:
            raise ServiceValidationError(translation_domain=DOMAIN, translation_key="no_hub")
        if len(entries) > 1 and "config_entry_id" not in call.data:
            raise ServiceValidationError(translation_domain=DOMAIN, translation_key="several_hubs")
        await entries[0].runtime_data.async_run_action(call.data[ATTR_ACTION_ID])

    hass.services.async_register(DOMAIN, SERVICE_RUN_ACTION, _run_action, schema=RUN_ACTION_SCHEMA)
    return True


async def async_setup_entry(hass: HomeAssistant, entry: CenteroConfigEntry) -> bool:
    client = CenteroClient(
        entry.data[CONF_HOST],
        entry.data.get(CONF_USERNAME, ""),
        entry.data.get(CONF_PASSWORD, ""),
        session=async_get_clientsession(hass),
    )
    coordinator = CenteroCoordinator(hass, entry, client)
    await coordinator.async_load()
    await coordinator.async_config_entry_first_refresh()
    entry.runtime_data = coordinator

    dr.async_get(hass).async_get_or_create(
        config_entry_id=entry.entry_id,
        identifiers={(DOMAIN, entry.unique_id or entry.entry_id)},
        name="Elero Centero Home",
        manufacturer="Elero",
        model="Centero Home",
        configuration_url=f"http://{entry.data[CONF_HOST]}",
    )

    await hass.config_entries.async_forward_entry_setups(entry, PLATFORMS)
    entry.async_on_unload(entry.add_update_listener(_async_reload))
    return True


async def _async_reload(hass: HomeAssistant, entry: CenteroConfigEntry) -> None:
    await hass.config_entries.async_reload(entry.entry_id)


async def async_unload_entry(hass: HomeAssistant, entry: CenteroConfigEntry) -> bool:
    return await hass.config_entries.async_unload_platforms(entry, PLATFORMS)


async def async_remove_entry(hass: HomeAssistant, entry: CenteroConfigEntry) -> None:
    """Delete the stored shadow movements with the entry."""
    await Store(hass, 1, f"{DOMAIN}.{entry.entry_id}").async_remove()


async def async_remove_config_entry_device(
    hass: HomeAssistant, entry: CenteroConfigEntry, device: dr.DeviceEntry
) -> bool:
    """Allow removing a shutter's device once the hub no longer reports that shutter (never the hub itself)."""
    coordinator = getattr(entry, "runtime_data", None)
    if coordinator is None:
        return False  # not set up (the hub can't be reached): unknown whether the hub still has this shutter
    hub_id = entry.unique_id or entry.entry_id
    addresses = set(coordinator.data or {})
    for domain, identifier in device.identifiers:
        if domain == DOMAIN and identifier.startswith(f"{hub_id}_"):
            return identifier.removeprefix(f"{hub_id}_") not in addresses
    return False
