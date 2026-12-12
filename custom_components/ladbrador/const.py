"""Constants for Ladbrador smart EV charging."""

from __future__ import annotations

DOMAIN = "ladbrador"

PLATFORMS = ["binary_sensor", "number", "select", "sensor", "time"]

# Config keys
CONF_CHARGER_DEVICE = "charger_device"
CONF_GRID_POWER = "grid_power_sensor"
CONF_PRICE_SOURCE = "price_source"
CONF_NORDPOOL_ENTRY = "nordpool_entry"
CONF_NORDPOOL_AREA = "nordpool_area"
CONF_TIBBER_HOME = "tibber_home"
CONF_GRID_FEE_DAY = "grid_fee_day"
CONF_GRID_FEE_NIGHT = "grid_fee_night"
CONF_SOC_SENSOR = "soc_sensor"
# The car's own charge limit (%). Ladbrador reads it to size the plan.
CONF_CHARGE_LIMIT = "charge_limit_entity"
CONF_BATTERY_KWH = "battery_kwh"
CONF_EFFICIENCY = "efficiency"
# Learn grid kWh per battery percent from charging sessions
CONF_LEARN_ENERGY = "learn_energy"
CONF_FALLBACK_KWH = "fallback_kwh"
CONF_VOLTS = "volts"
CONF_PHASES = "phases"
CONF_MIN_AMPS = "min_amps"
CONF_MAX_AMPS = "max_amps"
CONF_PERIOD_MINUTES = "period_minutes"
CONF_MARGIN = "margin"
CONF_PRICE_REGIME = "price_regime"
CONF_FIXED_PRICE = "fixed_price"

PRICE_TIBBER = "tibber"
PRICE_NORDPOOL = "nordpool"
PRICE_NONE = "none"
PRICE_SOURCES = [PRICE_TIBBER, PRICE_NORDPOOL, PRICE_NONE]

# Electricity contract. With Norgespris or a fixed price, the energy price
# is the same every hour, so only the grid fee varies.
REGIME_SPOT = "spot"
REGIME_NORGESPRIS = "norgespris"
REGIME_FIXED = "fixed"
PRICE_REGIMES = [REGIME_SPOT, REGIME_NORGESPRIS, REGIME_FIXED]
CONF_SUBSIDY_THRESHOLD = "subsidy_threshold"
# Planner tie-break (see planner.make_plan)
CONF_TIE_BAND = "tie_band"
CONF_RESERVE_MINUTES = "reserve_minutes"
# Strømstønad: 90 % of the hourly area spot price above the threshold
# (lov om Norgespris og strømstønad til husholdninger § 6). Not with
# Norgespris (§ 8). Threshold 77 øre/kWh excl. VAT in 2026.
SUBSIDY_RATE = 0.9
DEFAULTS = {
    CONF_PRICE_REGIME: REGIME_SPOT,
    # Norgespris 2026 excluding VAT (Nord-Norge has no VAT on electricity)
    CONF_FIXED_PRICE: 0.40,
    CONF_SUBSIDY_THRESHOLD: 0.77,
    CONF_TIE_BAND: 0.05,
    CONF_RESERVE_MINUTES: 60,
    CONF_PRICE_SOURCE: PRICE_TIBBER,
    CONF_NORDPOOL_AREA: "NO4",
    CONF_TIBBER_HOME: "",
    CONF_GRID_FEE_DAY: 0.0,
    CONF_GRID_FEE_NIGHT: 0.0,
    CONF_BATTERY_KWH: 77.0,
    CONF_EFFICIENCY: 0.9,
    CONF_LEARN_ENERGY: True,
    CONF_FALLBACK_KWH: 20.0,
    CONF_VOLTS: 230.0,
    CONF_PHASES: 1,
    CONF_MIN_AMPS: 6,
    CONF_MAX_AMPS: 32,
    CONF_PERIOD_MINUTES: 60,
    CONF_MARGIN: 0.95,
}

# Modes (select entity)
MODE_SMART = "smart"
MODE_NOW = "now"
MODE_PAUSE = "pause"
MODE_OFF = "off"
MODES = [MODE_SMART, MODE_NOW, MODE_PAUSE, MODE_OFF]

# Status values (enum sensor)
ST_DISCONNECTED = "disconnected"
ST_WAITING = "waiting"
ST_CHARGING = "charging"
ST_LIMITED = "limited"
ST_PEAK_PAUSE = "peak_pause"
ST_DONE = "done"
ST_PAUSED = "paused"
ST_NOT_CONTROLLED = "not_controlled"
ST_NO_PRICES = "no_prices"
ST_STALE_METER = "stale_meter"
ST_ERROR = "error"
STATUSES = [
    ST_DISCONNECTED,
    ST_WAITING,
    ST_CHARGING,
    ST_LIMITED,
    ST_PEAK_PAUSE,
    ST_DONE,
    ST_PAUSED,
    ST_NOT_CONTROLLED,
    ST_NO_PRICES,
    ST_STALE_METER,
    ST_ERROR,
]

# Defaults for user-adjustable entities
DEFAULT_DEPARTURE = "07:00"
DEFAULT_PERIOD_LIMIT_KWH = 10.0

# Control loop timing (seconds)
CONTROL_INTERVAL = 10
METER_STALE_AFTER = 180
# Tomorrow's spot prices are published around 13:00. Ask a few minutes
# later: the price service is often overloaded on the hour.
TOMORROW_PRICES_FROM = (13, 5)
# After a failed charger command, wait this long before the next try,
# doubling up to the maximum. Lowering the current is retried at the
# shortest wait.
COMMAND_RETRY_MIN = 30
COMMAND_RETRY_MAX = 300
RESUME_AFTER = 90
RESUME_MIN_INTERVAL = 600
# Seconds between attempts to set Easee's smart charging switch
SMART_SWITCH_RETRY = 300
# Easee clears the dynamic limit on reboot and plug-in; re-send ours if the
# charger reports something else for this long after our last command.
RESYNC_AFTER = 60
# When the car is full, Ladbrador keeps current available for heating the
# cabin, under the energy limit. It lowers that current as needed, but
# raises it at most this often (seconds), since the car mostly draws
# nothing and each change is a command to the Easee cloud.
FULL_RAISE_DELAY = 900

# The charger's power and the grid meter report a change of current at
# different times, and house load is the difference between them. Keep
# the last house load this long after lowering, after raising (the car
# ramps up slowly) and after a jump in the charger's power; never longer
# than SETTLE_MAX in all.
SETTLE_DOWN = 20
SETTLE_UP = 40
SETTLE_JUMP_W = 500
SETTLE_MAX = 60
# A battery reading this soon after charging may still lag behind it.
SOC_LAG = 900
