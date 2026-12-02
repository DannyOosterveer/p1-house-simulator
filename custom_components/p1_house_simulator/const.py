"""Constants for the P1 House Simulator integration."""

from __future__ import annotations

import logging
from typing import Final

# The domain is also the folder name and the "domain" key in manifest.json.
# The display name lives in manifest.json and hacs.json only.
DOMAIN: Final = "p1_house_simulator"
LOGGER = logging.getLogger(__package__)

MANUFACTURER: Final = "Benefactus"

# Config entry data / options
CONF_PHASES: Final = "phases"
CONF_VOLTAGE: Final = "voltage"
CONF_SEND_INTERVAL: Final = "send_interval"
CONF_ZERO_DEFAULT_CURRENT: Final = "zero_default_current"

PHASES_SINGLE: Final = "1"
PHASES_THREE: Final = "3"

DEFAULT_PHASES: Final = PHASES_SINGLE
DEFAULT_VOLTAGE: Final = 230
DEFAULT_SEND_INTERVAL: Final = 30
MIN_SEND_INTERVAL: Final = 5
MAX_SEND_INTERVAL: Final = 240
DEFAULT_BASE_LOAD: Final = 200.0

# Subentry types
SUBENTRY_APPLIANCE: Final = "appliance"
SUBENTRY_SOLAR: Final = "solar"
SUBENTRY_BATTERY: Final = "battery"

# Subentry data
CONF_POWER: Final = "power"
CONF_PHASE: Final = "phase"
CONF_PEAK_POWER: Final = "peak_power"
CONF_MODE: Final = "mode"
CONF_TILT: Final = "tilt"
CONF_ORIENTATION: Final = "orientation"
CONF_SIGN: Final = "sign"

SOLAR_MODE_MANUAL: Final = "manual"
SOLAR_MODE_SUN: Final = "sun"
SOLAR_MODE_VARIABLE: Final = "variable"

SIGN_CHARGING: Final = "charging"
SIGN_DISCHARGING: Final = "discharging"

# Behaviour
POLL_INTERVAL: Final = 5  # seconds between meterdata.json reads
SEND_DEBOUNCE: Final = 0.5  # seconds to collect changes before sending
CLOUD_TICK: Final = 2  # seconds between recalculations while clouds pass
SUN_TICK: Final = 30  # seconds between recalculations of the sun curve
DEFAULT_CLOUD_ACTIVITY: Final = 50.0
CLOCK_MAX_DRIFT: Final = 10  # seconds of drift before the clock is set again
CLOCK_MIN_SYNC_GAP: Final = 60  # seconds between two clock corrections
CLOCK_SYNC_INTERVAL: Final = 3600  # seconds between unconditional clock syncs

# Settings on the simulator (case-sensitive)
SETTING_DEFAULT_CURRENT: Final = "DEFAULT_CURRENT"
SETTING_POWERCHANGE_TIMEOUT: Final = "POWERCHANGE_TIMEOUT"
