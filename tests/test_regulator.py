import pytest

from conftest import regulator as r

CFG = r.RegulatorConfig(min_amps=6, max_amps=32, margin=1.0)


def test_allowed_watts_start_of_hour():
    # 10 kWh limit, nothing used, house 2 kW: charger may use 8 kW
    assert r.allowed_charger_watts(10, 0, 3600, 2000, 1.0) == pytest.approx(8000)


def test_allowed_watts_overused():
    # 9 kWh used with 30 min left: 1 kWh -> 2 kW average, house 3 kW
    assert r.allowed_charger_watts(10, 9, 1800, 3000, 1.0) == pytest.approx(-1000)


def test_allowed_watts_last_minute_is_bounded():
    # seconds_left is clamped to 60 so the result stays finite
    assert r.allowed_charger_watts(10, 9.9, 1, 0, 1.0) == pytest.approx(6000)


def test_desired_amps():
    assert r.desired_amps(8000, 230, CFG) == 32  # 34 A, capped at max
    assert r.desired_amps(2300, 230, CFG) == 10
    assert r.desired_amps(1300, 230, CFG) == 0  # 5 A is below the minimum
    assert r.desired_amps(-500, 230, CFG) == 0


def test_lower_fast_but_not_twice_in_a_row():
    assert r.next_setpoint(32, 20, since_change=999, cfg=CFG) == 20
    assert r.next_setpoint(32, 20, since_change=5, cfg=CFG) == 32


def test_ignore_small_decreases():
    assert r.next_setpoint(16, 15, 999, CFG) == 16


def test_small_raises_wait_longer():
    # 1 Dec 2026: 29 A for 37 minutes with 32 A allowed.
    assert r.next_setpoint(29, 32, since_change=250, cfg=CFG) == 29
    assert r.next_setpoint(29, 32, since_change=300, cfg=CFG) == 32


def test_raise_slowly_in_halves():
    assert r.next_setpoint(10, 30, since_change=60, cfg=CFG) == 10
    assert r.next_setpoint(10, 30, since_change=200, cfg=CFG) == 20


def test_start_from_zero_goes_straight_to_target():
    assert r.next_setpoint(0, 24, 200, CFG) == 24


def test_drop_to_zero_always_applies():
    assert r.next_setpoint(7, 0, 999, CFG) == 0


def test_hard_limit_overrides_down_delay():
    # Holding 32 A would break the limit itself: lower at once.
    assert r.next_setpoint(32, 20, since_change=5, cfg=CFG, hard_target=25) == 20
    # Only the margin is at risk: wait out the delay.
    assert r.next_setpoint(32, 20, since_change=5, cfg=CFG, hard_target=32) == 32


def simulate_hour(house_at, cfg, use_hard=True, limit=10.0, wpa=222.0, dt=10):
    """One hour with control every dt seconds. Returns the hour's kWh."""
    used, setpoint, since = 0.0, 0, 999.0
    for t in range(0, 3600, dt):
        house = house_at(t)
        left = 3600 - t
        target = r.desired_amps(r.allowed_charger_watts(limit, used, left, house, cfg.margin), wpa, cfg)
        hard = r.desired_amps(r.allowed_charger_watts(limit, used, left, house, 1.0), wpa, cfg)
        new = r.next_setpoint(setpoint, target, since, cfg, hard if use_hard else None)
        since = 0 if new != setpoint else since + dt
        setpoint = new
        used += (house + setpoint * wpa) * dt / 3_600_000
    return used


def test_hour_simulation_stays_under_limit():
    """Varying house load: the hour stays under the limit."""
    cfg = r.RegulatorConfig()
    used = simulate_hour(lambda t: 6000 if 1200 <= t < 2400 else 2000, cfg)  # oven 20 min
    assert used <= 10.0
    assert used > 0.85 * 10.0  # and we did not waste much of it


@pytest.mark.parametrize("spike_start", [600, 1800, 3000, 3300, 3480])
def test_late_spikes_stay_under_limit(spike_start):
    """A 7 kW load (oven + kettle + heater) turns on for 5 minutes at
    various times, with the robot's 60 s down delay."""
    cfg = r.RegulatorConfig()
    used = simulate_hour(lambda t: 2500 + (7000 if spike_start <= t < spike_start + 300 else 0), cfg)
    assert used <= 10.0


def test_restart_after_a_budget_pause_is_cautious():
    cfg = r.RegulatorConfig()
    # Plain start from 0 (plan begins, user resumes): full target at once
    assert r.next_setpoint(0, 20, 300, cfg) == 20
    # After a pause for the budget: half the target, at least the minimum
    assert r.next_setpoint(0, 20, 300, cfg, cautious=True) == 10
    assert r.next_setpoint(0, 9, 300, cfg, cautious=True) == 6
    # Not enough room above the minimum: stay paused
    assert r.next_setpoint(0, 7, 300, cfg, cautious=True) == 0
    # The usual wait before raising still applies
    assert r.next_setpoint(0, 20, 100, cfg, cautious=True) == 0
