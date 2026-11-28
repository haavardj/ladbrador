"""Keep the household's energy per metering period under a limit.

Pure Python: no Home Assistant imports, so it can be unit tested alone.

The grid tariff charges for the energy used in a period (usually one
hour). Given the energy used so far in the period and the house load
without the car, compute how much current the charger may draw for the
rest of the period, then move the charger setpoint with hysteresis so
the cloud API is not flooded with small changes.
"""

from __future__ import annotations

import math
from dataclasses import dataclass


@dataclass(frozen=True)
class RegulatorConfig:
    min_amps: int = 6
    max_amps: int = 32
    margin: float = 0.95  # aim below the limit to absorb meter delay
    # Timing from the user's old charging robot, which ran for a long time
    # without trouble. Lowering waits down_delay unless holding the current
    # setpoint would break the limit itself (see next_setpoint).
    down_delay: float = 60.0  # s between changes when lowering
    up_delay: float = 200.0  # s between changes when raising
    down_step: int = 2  # A; smaller decreases are ignored
    up_step: int = 4  # A; smaller increases are ignored


def allowed_charger_watts(
    limit_kwh: float,
    used_kwh: float,
    seconds_left: float,
    house_w: float,
    margin: float,
) -> float:
    """Charger power that ends the period exactly at limit*margin,
    assuming the house load stays where it is."""
    budget_kwh = limit_kwh * margin - used_kwh
    seconds_left = max(seconds_left, 60.0)
    allowed_avg_w = budget_kwh * 3_600_000 / seconds_left
    return allowed_avg_w - house_w


def desired_amps(charger_w: float, watts_per_amp: float, cfg: RegulatorConfig) -> int:
    """Whole amps the charger may use; 0 when below the car's minimum."""
    if watts_per_amp <= 0:
        return 0
    amps = math.floor(charger_w / watts_per_amp)
    amps = min(amps, cfg.max_amps)
    return amps if amps >= cfg.min_amps else 0


def next_setpoint(
    current: int,
    target: int,
    since_change: float,
    cfg: RegulatorConfig,
    hard_target: int | None = None,
) -> int:
    """Move from current toward target. Lower sooner than raising, raise
    in halves, ignore small changes.

    `target` is the amps that end the period at limit*margin. `hard_target`
    is the amps that end it exactly at the limit (margin 1). If the current
    setpoint is above hard_target, holding it would break the limit, so
    lower to target at once, ignoring down_delay and down_step.
    """
    if target == current:
        return current
    if target < current:
        if hard_target is not None and current > hard_target:
            return target
        if since_change < cfg.down_delay:
            return current
        if target == 0 or current - target >= cfg.down_step:
            return target
        return current
    if since_change < cfg.up_delay:
        return current
    if current == 0:
        return target
    if target - current >= cfg.up_step:
        return min(target, current + math.ceil((target - current) / 2))
    return current
