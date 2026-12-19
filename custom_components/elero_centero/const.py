"""Constants for Elero Centero."""

from __future__ import annotations

DOMAIN = "elero_centero"

CONF_NAMES = "names"
CONF_ASSUME_AFTER = "assume_after"
CONF_SCAN_INTERVAL = "scan_interval"
CONF_SHADOW = "shadow"  # addresses of shutters with a shadow position saved in the motor

DEFAULT_USERNAME = "user"
DEFAULT_ASSUME_AFTER = 90  # seconds; the hub can take minutes to report that a shutter reached its end position
MIN_ASSUME_AFTER = 20
MAX_ASSUME_AFTER = 300

DEFAULT_SCAN_INTERVAL = 15  # minutes between reads while nothing moves
MIN_SCAN_INTERVAL = 1
MAX_SCAN_INTERVAL = 60
MOVING_SCAN_INTERVAL = 10  # seconds between reads while a shutter moves, until the assumed end position
CONFIRM_SCAN_INTERVAL = 30  # seconds between reads after that, until the hub reports the end position
CONFIRM_WINDOW = 360  # seconds after a command to keep waiting for the hub's end position
REFRESH_AFTER_COMMAND = 1.5  # seconds; the hub reports the new movement right after a command

SERVICE_RUN_ACTION = "run_action"
ATTR_ACTION_ID = "action_id"
