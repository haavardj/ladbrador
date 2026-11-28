from datetime import datetime, timedelta
from zoneinfo import ZoneInfo

import pytest

from conftest import meter as m

TZ = ZoneInfo("Europe/Oslo")
HOUR = timedelta(hours=1)


def t(h, mi=0, s=0, day=27):
    return datetime(2026, 11, day, h, mi, s, tzinfo=TZ)


def test_constant_load_full_hour():
    pm = m.PeriodMeter(HOUR)
    pm.add(t(12), 6000)
    assert pm.complete
    assert pm.used_kwh(t(12, 30)) == pytest.approx(3.0)
    assert pm.used_kwh(t(12, 59, 59)) == pytest.approx(6000 * 3599 / 3_600_000)


def test_value_holds_until_next_reading():
    pm = m.PeriodMeter(HOUR)
    pm.add(t(12), 2000)
    pm.add(t(12, 30), 8000)  # 2 kW for 30 min, then 8 kW
    assert pm.used_kwh(t(12, 45)) == pytest.approx(1.0 + 2.0)


def test_rollover_splits_reading():
    pm = m.PeriodMeter(HOUR)
    pm.add(t(12, 50), 6000)
    # next reading after the hour: 12:50-13:00 counts in the old hour,
    # 13:00-13:10 in the new one
    pm.add(t(13, 10), 0)
    assert pm.used_kwh(t(13, 20)) == pytest.approx(1.0)
    assert pm.complete


def test_rollover_without_new_reading():
    pm = m.PeriodMeter(HOUR)
    pm.add(t(12, 0), 3000)
    assert pm.used_kwh(t(14, 15)) == pytest.approx(0.75)


def test_quarter_hour_period():
    pm = m.PeriodMeter(timedelta(minutes=15))
    pm.add(t(12, 10), 4000)
    assert pm.used_kwh(t(12, 20)) == pytest.approx(4000 * 5 / 60 / 1000)


def test_start_mid_period_is_incomplete_until_filled():
    pm = m.PeriodMeter(HOUR)
    pm.add(t(12, 40), 6000)
    assert not pm.complete
    assert pm.used_kwh(t(12, 50)) == pytest.approx(1.0)
    pm.fill_missing_start()  # assume 6 kW also 12:00-12:40
    assert pm.complete
    assert pm.used_kwh(t(12, 50)) == pytest.approx(5.0)


def test_seed_from_history():
    pm = m.PeriodMeter(HOUR)
    # history: state at period start (recorded 11:58), change at 12:20
    history = [(t(11, 58), 3000), (t(12, 20), 9000)]
    pm.seed(history, now=t(12, 30))
    assert pm.complete
    assert pm.used_kwh(t(12, 30)) == pytest.approx(1.0 + 1.5)
    pm.add(t(12, 40), 0)
    assert pm.used_kwh(t(12, 50)) == pytest.approx(1.0 + 3.0)


def test_unavailable_keeps_last_value():
    pm = m.PeriodMeter(HOUR)
    pm.add(t(12), 4000)
    pm.add(t(12, 15), None)
    assert pm.used_kwh(t(12, 30)) == pytest.approx(2.0)


def test_unknown_start_counts_nothing_until_first_value():
    pm = m.PeriodMeter(HOUR)
    pm.add(t(12), None)
    pm.add(t(12, 30), 4000)
    assert pm.used_kwh(t(12, 45)) == pytest.approx(1.0)
    assert not pm.complete


def test_dst_change_hour():
    # 2026-10-25: clocks go from 03:00 CEST back to 02:00 CET (01:00 UTC).
    # The repeated 02:xx hour is still its own metering hour.
    utc = ZoneInfo("UTC")
    pm = m.PeriodMeter(HOUR)
    pm.add(datetime(2026, 10, 25, 0, 30, tzinfo=utc), 3600)  # 02:30 CEST
    later = datetime(2026, 10, 25, 1, 30, tzinfo=utc)  # 02:30 CET
    assert later.astimezone(TZ).hour == 2
    assert pm.used_kwh(later) == pytest.approx(1.8)  # 01:00-01:30 UTC only
