"""The hub's shutter states. No Home Assistant imports."""

from __future__ import annotations

import json
from dataclasses import dataclass
from enum import StrEnum


class Movement(StrEnum):
    """What a shutter is doing, as far as the hub knows."""

    OPEN = "open"
    CLOSED = "closed"
    PARTIAL = "partial"  # intermediate, ventilation or stopped somewhere in between
    OPENING = "opening"
    CLOSING = "closing"
    PROBLEM = "problem"  # blocked, overheated or no answer from the motor
    UNKNOWN = "unknown"


# Elero status codes, as the last two hex digits of the hub's "state" (for example "1001").
STATUS = {
    0x00: ("no_information", Movement.UNKNOWN),
    0x01: ("top", Movement.OPEN),
    0x02: ("bottom", Movement.CLOSED),
    0x03: ("intermediate", Movement.PARTIAL),
    0x04: ("ventilation", Movement.PARTIAL),
    0x05: ("blocked", Movement.PROBLEM),
    0x06: ("overheated", Movement.PROBLEM),
    0x07: ("timeout", Movement.PROBLEM),
    0x08: ("start_up", Movement.OPENING),
    0x09: ("start_down", Movement.CLOSING),
    0x0A: ("moving_up", Movement.OPENING),
    0x0B: ("moving_down", Movement.CLOSING),
    0x0D: ("stopped", Movement.PARTIAL),
    0x0E: ("top_tilt", Movement.OPEN),
    0x0F: ("bottom_intermediate", Movement.CLOSED),
}

# Commands for SendSC with type ER: the shutter's address followed by one of these.
CMD_DOWN = "00"
CMD_UP = "01"
CMD_STOP = "02"
CMD_SHADOW = "0B"  # the motor's own intermediate ("shadow") position, if one is saved in the motor


class ResponseError(ValueError):
    """The hub answered something this integration doesn't understand."""


@dataclass(frozen=True, slots=True)
class Shutter:
    """One Elero shutter as the hub reports it in GetStates."""

    address: str  # two hex digits, upper case, as the hub reports it ("01")
    sid: str
    status: int  # the Elero status code
    updated: int | None  # Unix time of the hub's last update for this shutter

    @property
    def status_name(self) -> str:
        return STATUS.get(self.status, (f"code_{self.status:02x}", Movement.UNKNOWN))[0]

    @property
    def movement(self) -> Movement:
        return STATUS.get(self.status, ("", Movement.UNKNOWN))[1]


def split_response(text: str) -> tuple[str, object]:
    """Split "{XC_SUC}[...]" or "{XC_ERR}{...}" into the marker and the JSON after it."""
    text = text.strip()
    if text.startswith("{XC_SUC}"):
        marker, rest = "XC_SUC", text[len("{XC_SUC}") :]
    elif text.startswith("{XC_ERR}"):
        marker, rest = "XC_ERR", text[len("{XC_ERR}") :]
    elif text.startswith('{"XC_ERR"'):
        marker, rest = "XC_ERR", text
    else:
        raise ResponseError("unexpected answer from the hub")
    rest = rest.strip()
    if not rest:
        return marker, None
    try:
        payload = json.loads(rest)
    except ValueError as err:
        raise ResponseError("unexpected answer from the hub") from err
    if marker == "XC_ERR" and isinstance(payload, dict) and isinstance(payload.get("XC_ERR"), dict):
        payload = payload["XC_ERR"]
    return marker, payload


def parse_shutters(payload: object) -> dict[str, Shutter]:
    """The Elero shutters in a GetStates answer, by address. Other device types are skipped."""
    if not isinstance(payload, list):
        raise ResponseError("unexpected answer from the hub")
    shutters: dict[str, Shutter] = {}
    for item in payload:
        if not isinstance(item, dict) or item.get("type") != "ER":
            continue
        address = str(item.get("adr", "")).upper()
        state = str(item.get("state", ""))
        if len(address) != 2 or len(state) < 2:
            continue
        try:
            int(address, 16)
            status = int(state[-2:], 16)
        except ValueError:
            continue
        updated: int | None = None
        ts = item.get("ts")
        if isinstance(ts, dict) and isinstance(ts.get("m"), str):
            try:
                updated = int(ts["m"], 16)
            except ValueError:
                updated = None
        shutters[address] = Shutter(address=address, sid=str(item.get("sid", "")), status=status, updated=updated)
    return shutters
