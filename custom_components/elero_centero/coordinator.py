"""Coordinator: reads the shutters from the hub and sends commands."""

from __future__ import annotations

import asyncio
import logging
import time
from collections.abc import Awaitable, Callable
from datetime import timedelta

from homeassistant.config_entries import ConfigEntry
from homeassistant.core import HomeAssistant
from homeassistant.exceptions import ConfigEntryAuthFailed, HomeAssistantError
from homeassistant.helpers.update_coordinator import DataUpdateCoordinator, UpdateFailed

from .api import CenteroAuthError, CenteroClient, CenteroError
from .const import (
    CONF_ASSUME_AFTER,
    DEFAULT_ASSUME_AFTER,
    DOMAIN,
    MOVING_SCAN_INTERVAL,
    REFRESH_AFTER_COMMAND,
    SCAN_INTERVAL,
)
from .model import Movement, Shutter

_LOGGER = logging.getLogger(__name__)

_MOVING = (Movement.OPENING, Movement.CLOSING)


class CenteroCoordinator(DataUpdateCoordinator[dict[str, Shutter]]):
    """Keeps the shutters' states in sync: every 15 seconds, every 5 while one moves."""

    def __init__(self, hass: HomeAssistant, entry: ConfigEntry, client: CenteroClient) -> None:
        super().__init__(
            hass,
            _LOGGER,
            config_entry=entry,
            name=DOMAIN,
            update_interval=timedelta(seconds=SCAN_INTERVAL),
        )
        self.client = client
        # When this integration last sent a command per shutter (Unix time), for the assumed end position.
        self._commanded: dict[str, float] = {}
        self._refresh_task: asyncio.Task | None = None

    @property
    def assume_after(self) -> int:
        return int(self.config_entry.options.get(CONF_ASSUME_AFTER, DEFAULT_ASSUME_AFTER))

    async def _async_update_data(self) -> dict[str, Shutter]:
        try:
            shutters = await self.client.get_shutters()
        except CenteroAuthError as err:
            raise ConfigEntryAuthFailed(str(err)) from err
        except CenteroError as err:
            raise UpdateFailed(str(err)) from err
        now = time.time()
        moving = any(s.movement in _MOVING and now - (s.updated or 0) < self.assume_after for s in shutters.values())
        self.update_interval = timedelta(seconds=MOVING_SCAN_INTERVAL if moving else SCAN_INTERVAL)
        return shutters

    def movement(self, address: str) -> tuple[Movement, bool]:
        """The shutter's movement, and whether it's assumed rather than reported.

        The hub can take minutes to hear that a shutter reached its end position. A movement that has lasted
        longer than the configured time counts as finished until the hub reports the real position.
        """
        shutter = (self.data or {}).get(address)
        if shutter is None:
            return Movement.UNKNOWN, False
        movement = shutter.movement
        if movement not in _MOVING:
            return movement, False
        started = max(filter(None, (shutter.updated, self._commanded.get(address))), default=None)
        if started is None or time.time() - started < self.assume_after:
            return movement, False
        return (Movement.OPEN if movement is Movement.OPENING else Movement.CLOSED), True

    async def async_command(self, address: str, send: Callable[[str], Awaitable[None]]) -> None:
        """Send a command to one shutter, then read the hub again shortly after."""
        try:
            await send(address)
        except CenteroAuthError as err:
            self.config_entry.async_start_reauth(self.hass)
            raise HomeAssistantError(str(err)) from err
        except CenteroError as err:
            raise HomeAssistantError(str(err)) from err
        self._commanded[address] = time.time()
        self._schedule_refresh()

    async def async_run_action(self, action_id: str) -> None:
        try:
            await self.client.run_action(action_id)
        except CenteroAuthError as err:
            self.config_entry.async_start_reauth(self.hass)
            raise HomeAssistantError(str(err)) from err
        except CenteroError as err:
            raise HomeAssistantError(str(err)) from err
        self._schedule_refresh()

    def _schedule_refresh(self) -> None:
        if self._refresh_task and not self._refresh_task.done():
            self._refresh_task.cancel()
        self._refresh_task = self.config_entry.async_create_background_task(
            self.hass, self._refresh_soon(), f"{DOMAIN} refresh after command"
        )

    async def _refresh_soon(self) -> None:
        await asyncio.sleep(REFRESH_AFTER_COMMAND)
        await self.async_refresh()
