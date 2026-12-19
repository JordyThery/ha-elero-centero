"""Cover entities: one per Elero shutter."""

from __future__ import annotations

from typing import Any

from homeassistant.components.cover import CoverDeviceClass, CoverEntity, CoverEntityFeature
from homeassistant.core import HomeAssistant, callback
from homeassistant.helpers.entity_platform import AddConfigEntryEntitiesCallback

from . import CenteroConfigEntry
from .entity import CenteroEntity
from .model import Movement

PARALLEL_UPDATES = 0


async def async_setup_entry(
    hass: HomeAssistant,
    entry: CenteroConfigEntry,
    async_add_entities: AddConfigEntryEntitiesCallback,
) -> None:
    coordinator = entry.runtime_data
    known: set[str] = set()

    @callback
    def _add_new() -> None:
        new = [address for address in (coordinator.data or {}) if address not in known]
        if new:
            known.update(new)
            async_add_entities(CenteroCover(coordinator, address) for address in sorted(new))

    _add_new()
    entry.async_on_unload(coordinator.async_add_listener(_add_new))


class CenteroCover(CenteroEntity, CoverEntity):
    _attr_name = None  # the cover is the shutter's main entity: it takes the device's name
    _attr_device_class = CoverDeviceClass.SHUTTER
    _attr_supported_features = CoverEntityFeature.OPEN | CoverEntityFeature.CLOSE | CoverEntityFeature.STOP

    @property
    def _movement(self) -> tuple[Movement, bool]:
        return self.coordinator.movement(self.address)

    @property
    def is_closed(self) -> bool | None:
        movement, _ = self._movement
        if movement is Movement.CLOSED:
            return True
        if movement in (Movement.OPEN, Movement.PARTIAL, Movement.OPENING, Movement.CLOSING):
            return False  # a closing shutter is still partly open until it reaches the bottom
        return None  # unknown, or a problem the hub reports (blocked, overheated, no answer)

    @property
    def is_opening(self) -> bool:
        return self._movement[0] is Movement.OPENING

    @property
    def is_closing(self) -> bool:
        return self._movement[0] is Movement.CLOSING

    @property
    def assumed_state(self) -> bool:
        return self._movement[1]

    @property
    def extra_state_attributes(self) -> dict[str, Any]:
        shutter = (self.coordinator.data or {}).get(self.address)
        if shutter is None:
            return {}
        return {"elero_status": shutter.status_name, "address": self.address}

    async def async_open_cover(self, **kwargs: Any) -> None:
        await self.coordinator.async_command(self.address, self.coordinator.client.open, target=Movement.OPEN)

    async def async_close_cover(self, **kwargs: Any) -> None:
        await self.coordinator.async_command(
            self.address, self.coordinator.client.close_shutter, target=Movement.CLOSED
        )

    async def async_stop_cover(self, **kwargs: Any) -> None:
        await self.coordinator.async_command(self.address, self.coordinator.client.stop, target=None)
