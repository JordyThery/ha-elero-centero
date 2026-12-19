"""Diagnostics: the hub's shutter states and the options, without the connection details."""

from __future__ import annotations

from dataclasses import asdict
from typing import Any

from homeassistant.components.diagnostics import async_redact_data
from homeassistant.const import CONF_HOST, CONF_PASSWORD, CONF_USERNAME
from homeassistant.core import HomeAssistant

from . import CenteroConfigEntry

TO_REDACT = {CONF_HOST, CONF_PASSWORD, CONF_USERNAME}


async def async_get_config_entry_diagnostics(hass: HomeAssistant, entry: CenteroConfigEntry) -> dict[str, Any]:
    coordinator = entry.runtime_data
    shutters = {}
    for address, shutter in (coordinator.data or {}).items():
        movement, assumed = coordinator.movement(address)
        shutters[address] = {
            **asdict(shutter),
            "status_name": shutter.status_name,
            "movement": movement.value,
            "assumed": assumed,
        }
    return {
        "entry": async_redact_data(dict(entry.data), TO_REDACT),
        "options": dict(entry.options),
        "last_update_success": coordinator.last_update_success,
        "shutters": shutters,
    }
