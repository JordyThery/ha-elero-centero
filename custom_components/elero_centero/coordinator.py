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
    CONF_SCAN_INTERVAL,
    CONFIRM_SCAN_INTERVAL,
    CONFIRM_WINDOW,
    DEFAULT_ASSUME_AFTER,
    DEFAULT_SCAN_INTERVAL,
    DOMAIN,
    MOVING_SCAN_INTERVAL,
    REFRESH_AFTER_COMMAND,
)
from .model import Movement, Shutter

_LOGGER = logging.getLogger(__name__)

_MOVING = (Movement.OPENING, Movement.CLOSING)


class CenteroCoordinator(DataUpdateCoordinator[dict[str, Shutter]]):
    """Keeps the shutters' states in sync.

    The hub is a small device, so it's read rarely while nothing moves (every 15 minutes by default) and often
    only right after a movement starts, until it reports where the shutter stopped.
    """

    def __init__(self, hass: HomeAssistant, entry: ConfigEntry, client: CenteroClient) -> None:
        super().__init__(
            hass,
            _LOGGER,
            config_entry=entry,
            name=DOMAIN,
            update_interval=timedelta(minutes=entry.options.get(CONF_SCAN_INTERVAL, DEFAULT_SCAN_INTERVAL)),
        )
        self.client = client
        # Since when each moving shutter moves, by Home Assistant's clock (not the hub's): the time of the command,
        # or when a read first saw it moving.
        self._moving_since: dict[str, float] = {}
        self._refresh_task: asyncio.Task | None = None

    @property
    def assume_after(self) -> int:
        return int(self.config_entry.options.get(CONF_ASSUME_AFTER, DEFAULT_ASSUME_AFTER))

    @property
    def idle_interval(self) -> timedelta:
        return timedelta(minutes=int(self.config_entry.options.get(CONF_SCAN_INTERVAL, DEFAULT_SCAN_INTERVAL)))

    async def _async_update_data(self) -> dict[str, Shutter]:
        try:
            shutters = await self.client.get_shutters()
        except CenteroAuthError as err:
            raise ConfigEntryAuthFailed(str(err)) from err
        except CenteroError as err:
            raise UpdateFailed(str(err)) from err
        now = time.time()
        for address, shutter in shutters.items():
            if shutter.movement in _MOVING:
                self._moving_since.setdefault(address, now)
            else:
                self._moving_since.pop(address, None)
        self.update_interval = self._next_interval(shutters)
        return shutters

    def _next_interval(self, shutters: dict[str, Shutter]) -> timedelta:
        """Often while a shutter moves, less often while waiting for its end position, rarely otherwise."""
        now = time.time()
        interval = self.idle_interval
        for address, shutter in shutters.items():
            if shutter.movement not in _MOVING or address not in self._moving_since:
                continue
            age = now - self._moving_since[address]
            if age < self.assume_after:
                interval = min(interval, timedelta(seconds=MOVING_SCAN_INTERVAL))
            elif age < max(CONFIRM_WINDOW, self.assume_after + CONFIRM_SCAN_INTERVAL):
                interval = min(interval, timedelta(seconds=CONFIRM_SCAN_INTERVAL))
        return interval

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
        started = self._moving_since.get(address)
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
        self._moving_since[address] = time.time()
        self._refresh_after_command()

    async def async_run_action(self, action_id: str) -> None:
        try:
            await self.client.run_action(action_id)
        except CenteroAuthError as err:
            self.config_entry.async_start_reauth(self.hass)
            raise HomeAssistantError(str(err)) from err
        except CenteroError as err:
            raise HomeAssistantError(str(err)) from err
        self._refresh_after_command()

    def _refresh_after_command(self) -> None:
        if self._refresh_task and not self._refresh_task.done():
            self._refresh_task.cancel()
        self._refresh_task = self.config_entry.async_create_background_task(
            self.hass, self._refresh_soon(), f"{DOMAIN} refresh after command"
        )

    async def _refresh_soon(self) -> None:
        await asyncio.sleep(REFRESH_AFTER_COMMAND)
        await self.async_refresh()
