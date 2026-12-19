"""Constants for Elero Centero."""

from __future__ import annotations

DOMAIN = "elero_centero"

CONF_NAMES = "names"
CONF_ASSUME_AFTER = "assume_after"

DEFAULT_USERNAME = "user"
DEFAULT_ASSUME_AFTER = 90  # seconds; the hub can take minutes to report that a shutter reached its end position
MIN_ASSUME_AFTER = 20
MAX_ASSUME_AFTER = 600

SCAN_INTERVAL = 15  # seconds between reads while nothing moves
MOVING_SCAN_INTERVAL = 5  # seconds between reads while a shutter moves
REFRESH_AFTER_COMMAND = 1.5  # seconds; the hub reports the new movement right after a command

SERVICE_RUN_ACTION = "run_action"
ATTR_ACTION_ID = "action_id"
