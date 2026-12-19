"""Buttons: the shadow position, for shutters that have one saved in the motor."""

from __future__ import annotations

from homeassistant.components.button import ButtonEntity
from homeassistant.core import HomeAssistant, callback
from homeassistant.helpers import entity_registry as er
from homeassistant.helpers.entity_platform import AddConfigEntryEntitiesCallback

from . import CenteroConfigEntry
from .const import CONF_SHADOW
from .coordinator import CenteroCoordinator
from .entity import CenteroEntity
from .model import Movement

PARALLEL_UPDATES = 0


async def async_setup_entry(
    hass: HomeAssistant,
    entry: CenteroConfigEntry,
    async_add_entities: AddConfigEntryEntitiesCallback,
) -> None:
    coordinator = entry.runtime_data
    enabled = set(entry.options.get(CONF_SHADOW, []))

    # A shutter taken off the shadow list under Configure loses its button.
    registry = er.async_get(hass)
    for reg_entry in er.async_entries_for_config_entry(registry, entry.entry_id):
        if reg_entry.domain == "button" and reg_entry.unique_id.endswith("_shadow"):
            address = reg_entry.unique_id.removesuffix("_shadow").rsplit("_", 1)[-1]
            if address not in enabled:
                registry.async_remove(reg_entry.entity_id)

    known: set[str] = set()

    @callback
    def _add_new() -> None:
        new = [address for address in (coordinator.data or {}) if address in enabled and address not in known]
        if new:
            known.update(new)
            async_add_entities(CenteroShadowButton(coordinator, address) for address in sorted(new))

    _add_new()
    entry.async_on_unload(coordinator.async_add_listener(_add_new))


class CenteroShadowButton(CenteroEntity, ButtonEntity):
    _attr_translation_key = "shadow_position"

    def __init__(self, coordinator: CenteroCoordinator, address: str) -> None:
        super().__init__(coordinator, address)
        self._attr_unique_id = f"{self._attr_unique_id}_shadow"

    async def async_press(self) -> None:
        await self.coordinator.async_command(self.address, self.coordinator.client.shadow, target=Movement.PARTIAL)
