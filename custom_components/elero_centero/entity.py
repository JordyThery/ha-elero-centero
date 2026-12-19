"""Base entity: one device per shutter, linked to the hub."""

from __future__ import annotations

from homeassistant.helpers.device_registry import DeviceInfo
from homeassistant.helpers.update_coordinator import CoordinatorEntity

from .const import CONF_NAMES, DOMAIN
from .coordinator import CenteroCoordinator


def hub_identifier(coordinator: CenteroCoordinator) -> tuple[str, str]:
    return (DOMAIN, coordinator.config_entry.unique_id or coordinator.config_entry.entry_id)


def shutter_name(coordinator: CenteroCoordinator, address: str) -> str:
    return coordinator.config_entry.options.get(CONF_NAMES, {}).get(address) or f"Shutter {address}"


class CenteroEntity(CoordinatorEntity[CenteroCoordinator]):
    _attr_has_entity_name = True
    _attr_name = None

    def __init__(self, coordinator: CenteroCoordinator, address: str) -> None:
        super().__init__(coordinator)
        self.address = address
        hub_id = hub_identifier(coordinator)[1]
        self._attr_unique_id = f"{hub_id}_{address}"
        self._attr_device_info = DeviceInfo(
            identifiers={(DOMAIN, f"{hub_id}_{address}")},
            name=shutter_name(coordinator, address),
            manufacturer="Elero",
            model="Roller shutter",
            via_device=hub_identifier(coordinator),
        )

    @property
    def available(self) -> bool:
        return super().available and self.address in (self.coordinator.data or {})
