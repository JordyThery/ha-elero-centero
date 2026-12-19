"""Async client for the Elero Centero Home (a Mediola gateway) on the local network. No Home Assistant imports.

The hub takes its user name and password as query parameters (XC_USER, XC_PASS). aiohttp puts the full URL
in its exceptions, so errors raised here never include it: they would show the password in logs.
"""

from __future__ import annotations

import asyncio
import logging

import aiohttp

from .model import CMD_DOWN, CMD_SHADOW, CMD_STOP, CMD_UP, ResponseError, Shutter, parse_shutters, split_response

_LOGGER = logging.getLogger(__name__)

_TIMEOUT = aiohttp.ClientTimeout(total=10)
_ACCESS_DENIED = "000007"


class CenteroError(Exception):
    """The hub can't be reached or answered with an error."""


class CenteroAuthError(CenteroError):
    """The hub refused the user name or password."""


class CenteroClient:
    """Reads the shutters and sends commands. One request at a time: the hub is a small device."""

    def __init__(
        self,
        host: str,
        username: str,
        password: str,
        session: aiohttp.ClientSession | None = None,
    ) -> None:
        self.host = host.strip()
        self._username = username
        self._password = password
        self._session = session
        self._own_session = session is None
        self._lock = asyncio.Lock()

    async def close(self) -> None:
        if self._own_session and self._session is not None:
            await self._session.close()
            self._session = None

    async def get_shutters(self) -> dict[str, Shutter]:
        """All Elero shutters the hub knows, by address."""
        payload = await self._command("GetStates")
        try:
            return parse_shutters(payload)
        except ResponseError as err:
            raise CenteroError(str(err)) from err

    async def open(self, address: str) -> None:
        await self._send(address, CMD_UP)

    async def close_shutter(self, address: str) -> None:
        await self._send(address, CMD_DOWN)

    async def stop(self, address: str) -> None:
        await self._send(address, CMD_STOP)

    async def shadow(self, address: str) -> None:
        """Move to the shadow position saved in the motor. A motor without one doesn't move."""
        await self._send(address, CMD_SHADOW)

    async def run_action(self, action_id: str) -> None:
        """Run an action stored on the hub (as set up in the Centero app)."""
        await self._command("doAction", {"ID": action_id})

    async def _send(self, address: str, command: str) -> None:
        # The address as the hub reports it (hex), lower case as the Mediola apps send it: "0101" opens shutter 01.
        await self._command("SendSC", {"type": "ER", "data": f"{int(address, 16):02x}{command}"})

    async def _command(self, function: str, params: dict[str, str] | None = None) -> object:
        query = {"XC_FNC": function, **(params or {})}
        if self._username:
            query["XC_USER"] = self._username
        if self._password:
            query["XC_PASS"] = self._password
        if self._session is None:
            self._session = aiohttp.ClientSession()
        async with self._lock:
            try:
                async with self._session.get(
                    f"http://{self.host}/command",
                    params=query,
                    timeout=_TIMEOUT,
                    headers={"Connection": "close"},
                    allow_redirects=False,  # the query carries the password: never follow it elsewhere
                ) as resp:
                    status = resp.status
                    text = await resp.text(errors="replace")
            except TimeoutError:
                raise CenteroError(f"{function}: the hub didn't answer in time") from None
            except aiohttp.ClientError as err:
                raise CenteroError(f"{function}: can't reach the hub ({type(err).__name__})") from None
        if status != 200:
            raise CenteroError(f"{function} failed with HTTP {status}")
        try:
            marker, payload = split_response(text)
        except ResponseError as err:
            raise CenteroError(f"{function}: {err}") from None
        if marker == "XC_ERR":
            code = payload.get("code") if isinstance(payload, dict) else None
            message = payload.get("msg") if isinstance(payload, dict) else None
            if code == _ACCESS_DENIED:
                raise CenteroAuthError(f"{function}: the hub refused the user name or password")
            raise CenteroError(f"{function} failed: {message or 'error'} ({code or 'no code'})")
        _LOGGER.debug("%s answered %s", function, "with data" if payload is not None else "OK")
        return payload
