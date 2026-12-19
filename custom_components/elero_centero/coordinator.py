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
from homeassistant.helpers.storage import Store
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
        # Since when each moving shutter moves (monotonic clock, not the hub's): the time of the command, or when a
        # read first saw it moving.
        self._moving_since: dict[str, float] = {}
        # Shutters stopped from here: a "moving" report that lingers after a stop means stopped part way.
        self._stopped: set[str] = set()
        # Where a command from here sends a shutter, for the assumed end position (the shadow position is part way),
        # and the hub's timestamp of that movement: a new timestamp while still moving means a newer command, from
        # elsewhere, so the target no longer applies. The timestamp is only compared, never used as a clock.
        self._target: dict[str, Movement] = {}
        self._target_ts: dict[str, int | None] = {}
        # Shadow movements survive a restart or reload: {address: hub timestamp}.
        self._store: Store[dict[str, dict[str, int]]] = Store(hass, 1, f"{DOMAIN}.{entry.entry_id}")
        self._restored: dict[str, int] = {}
        self._saved: dict[str, int] = {}
        self._refresh_task: asyncio.Task | None = None

    async def async_load(self) -> None:
        stored = await self._store.async_load() or {}
        self._restored = dict(stored.get("partial", {}))
        self._saved = dict(self._restored)

    @property
    def assume_after(self) -> int:
        return int(self.config_entry.options.get(CONF_ASSUME_AFTER, DEFAULT_ASSUME_AFTER))

    @property
    def idle_interval(self) -> timedelta:
        return timedelta(minutes=int(self.config_entry.options.get(CONF_SCAN_INTERVAL, DEFAULT_SCAN_INTERVAL)))

    async def _async_update_data(self) -> dict[str, Shutter]:
        read_started = time.monotonic()
        try:
            shutters = await self.client.get_shutters()
        except CenteroAuthError as err:
            self.update_interval = self.idle_interval
            raise ConfigEntryAuthFailed(str(err)) from err
        except CenteroError as err:
            # A hub that doesn't answer gets the idle pace, not the fast one of a movement in progress.
            self.update_interval = self.idle_interval
            raise UpdateFailed(str(err)) from err
        now = time.monotonic()
        first_read = self.data is None
        # On the first read (after a restart or a reload), a shutter the hub still reports as moving is taken as a
        # finished movement: the hub may have missed its end position long ago.
        first_seen = now if not first_read else now - self._confirm_until
        for address, shutter in shutters.items():
            if self._moving_since.get(address, -1) >= read_started:
                continue  # a command was sent while this read was on its way: the next read tells
            if shutter.movement not in _MOVING:
                self._moving_since.pop(address, None)
                self._stopped.discard(address)
                self._forget_target(address)
                continue
            if address in self._stopped:
                continue
            if first_read and address in self._restored and self._restored[address] == shutter.updated:
                self._target[address] = Movement.PARTIAL  # still the shadow movement from before the restart
                self._target_ts[address] = shutter.updated
            elif address in self._target:
                if address not in self._target_ts:
                    self._target_ts[address] = shutter.updated  # the first read after the command
                elif self._target_ts[address] != shutter.updated:
                    self._forget_target(address)  # moved again, but not from here
                    self._moving_since[address] = now
            self._moving_since.setdefault(address, first_seen)
        self._restored = {}
        self._save_targets()
        self.update_interval = self._next_interval(shutters)
        return shutters

    @property
    def _confirm_until(self) -> int:
        """Seconds after the start of a movement to keep waiting for the hub's end position."""
        return max(CONFIRM_WINDOW, self.assume_after + CONFIRM_SCAN_INTERVAL)

    def _next_interval(self, shutters: dict[str, Shutter]) -> timedelta:
        """Often while a shutter moves, less often while waiting for its end position, rarely otherwise."""
        now = time.monotonic()
        interval = self.idle_interval
        for address, shutter in shutters.items():
            if shutter.movement not in _MOVING or address not in self._moving_since:
                continue
            age = now - self._moving_since[address]
            if age < self.assume_after:
                interval = min(interval, timedelta(seconds=MOVING_SCAN_INTERVAL))
            elif age < self._confirm_until:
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
        if address in self._stopped:
            return Movement.PARTIAL, True
        started = self._moving_since.get(address)
        if started is None or time.monotonic() - started < self.assume_after:
            return movement, False
        if address in self._target:
            return self._target[address], True
        return (Movement.OPEN if movement is Movement.OPENING else Movement.CLOSED), True

    async def async_command(
        self, address: str, send: Callable[[str], Awaitable[None]], *, target: Movement | None
    ) -> None:
        """Send a command to one shutter, then read the hub again shortly after.

        `target` is where the command sends the shutter: open, closed or part way (the shadow position). None is a
        stop, which ends the movement whatever the hub reports next.
        """
        await self._send(send(address))
        self._forget_target(address)
        if target is None:
            self._moving_since.pop(address, None)
            self._stopped.add(address)
        else:
            self._moving_since[address] = time.monotonic()
            self._target[address] = target
            self._stopped.discard(address)
        self._refresh_after_command()

    def _forget_target(self, address: str) -> None:
        self._target.pop(address, None)
        self._target_ts.pop(address, None)

    def _save_targets(self) -> None:
        partial = {
            address: ts
            for address, target in self._target.items()
            if target is Movement.PARTIAL and (ts := self._target_ts.get(address)) is not None
        }
        if partial != self._saved:
            self._saved = partial
            self._store.async_delay_save(lambda: {"partial": partial}, 1)

    async def async_run_action(self, action_id: str) -> None:
        await self._send(self.client.run_action(action_id))
        self._refresh_after_command()

    async def _send(self, request: Awaitable[None]) -> None:
        try:
            await request
        except CenteroAuthError as err:
            self.config_entry.async_start_reauth(self.hass)
            raise HomeAssistantError(translation_domain=DOMAIN, translation_key="invalid_auth") from err
        except CenteroError as err:
            raise HomeAssistantError(
                translation_domain=DOMAIN,
                translation_key="command_failed",
                translation_placeholders={"error": str(err)},
            ) from err

    def _refresh_after_command(self) -> None:
        if self._refresh_task and not self._refresh_task.done():
            self._refresh_task.cancel()
        self._refresh_task = self.config_entry.async_create_background_task(
            self.hass, self._refresh_soon(), f"{DOMAIN} refresh after command"
        )

    async def _refresh_soon(self) -> None:
        await asyncio.sleep(REFRESH_AFTER_COMMAND)
        await self.async_refresh()
