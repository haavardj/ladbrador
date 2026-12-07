import pytest

from conftest import capacity as cap

# 69.5 kWh at 0.91: the night of 4-5 Dec 2026 measured 0.761 grid kWh per %.
PER = 0.764


def session(first, last, per=PER, offset=0.0):
    trace = cap.SessionTrace()
    for soc in range(first + 1, last + 1):
        trace.step(soc - 1, soc, offset + (soc - first) * per)
    return trace


def test_slope_of_a_session():
    assert session(50, 73).kwh_per_percent() == pytest.approx(PER)


def test_short_sessions_do_not_count():
    assert session(70, 79).kwh_per_percent() is None
    assert session(70, 81).kwh_per_percent() == pytest.approx(PER)


def test_readings_late_by_a_fixed_amount_do_not_change_the_slope():
    assert session(50, 70, offset=0.4).kwh_per_percent() == pytest.approx(PER)


def test_readings_near_full_are_left_out():
    trace = session(78, 90)
    # The car tapers above 90 %: more energy per percent.
    for soc in range(91, 96):
        trace.step(soc - 1, soc, 12 * PER + (soc - 90) * 2.0)
    assert trace.kwh_per_percent() == pytest.approx(PER)


def test_a_falling_reading_starts_over_a_short_trace():
    trace = session(40, 45)
    trace.step(45, 44, 5.0)
    assert trace.points == []
    assert trace.kwh_per_percent() is None


def test_a_falling_reading_keeps_a_complete_measurement():
    # 7 Dec 2026: charged 62-80 %, then heating the cabin took 80 to 76 %
    # before the car was unplugged.
    trace = session(62, 80)
    trace.step(80, 79, 14.3)
    trace.step(79, 80, 16.0)  # a top-up after heating: not counted
    assert trace.closed
    assert trace.kwh_per_percent() == pytest.approx(PER)


def test_learned_after_two_sessions_as_the_median():
    learn = cap.EnergyPerPercent(77 / 0.9 / 100, "sensor.car")
    assert learn.add(0.765)
    assert learn.learned is None
    assert learn.add(0.761)
    assert learn.learned == pytest.approx(0.763)
    learn.add(0.90)
    assert learn.learned == pytest.approx(0.765)


def test_implausible_sessions_are_ignored():
    learn = cap.EnergyPerPercent(0.855, "sensor.car")
    assert not learn.add(0.3)  # another car's energy, or a broken reading
    assert not learn.add(1.5)
    assert not learn.add(None)
    assert learn.samples == []


def test_keeps_the_last_ten():
    learn = cap.EnergyPerPercent(0.8, "sensor.car")
    for i in range(15):
        learn.add(0.70 + i / 100)
    assert len(learn.samples) == cap.KEEP
    assert learn.samples[0] == pytest.approx(0.75)


def test_stored_samples_of_another_sensor_are_not_used():
    old = cap.EnergyPerPercent(0.8, "sensor.old_car")
    old.add(0.76)
    old.add(0.77)
    new = cap.EnergyPerPercent(0.8, "sensor.new_car")
    new.load(old.dump())
    assert new.samples == []
    same = cap.EnergyPerPercent(0.8, "sensor.old_car")
    same.load(old.dump())
    assert same.learned == pytest.approx(0.765)
    new.load(None)
