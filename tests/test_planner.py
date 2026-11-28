from datetime import datetime, timedelta
from zoneinfo import ZoneInfo

import pytest

from conftest import planner as p

TZ = ZoneInfo("Europe/Oslo")


def slots(start: datetime, prices: list[float]) -> list[p.PriceSlot]:
    return [
        p.PriceSlot(start + i * p.SLOT, start + (i + 1) * p.SLOT, price)
        for i, price in enumerate(prices)
    ]


def test_picks_cheapest_slots():
    now = datetime(2026, 11, 27, 18, 0, tzinfo=TZ)
    prices = slots(now, [5, 1, 3, 2, 4, 1])
    plan = p.make_plan(now, now + timedelta(hours=1, minutes=30), 4.0, prices, power_kw=8.0)
    # 8 kW * 0.25 h = 2 kWh per slot; need 2 slots: the two at price 1
    assert [s.price for s in plan.slots] == [1, 1]
    assert plan.feasible
    assert plan.cost == pytest.approx(4.0)


def test_tie_prefers_earlier_slot():
    now = datetime(2026, 11, 27, 18, 0, tzinfo=TZ)
    prices = slots(now, [2, 2, 2, 2])
    plan = p.make_plan(now, now + timedelta(hours=1), 2.0, prices, power_kw=8.0)
    assert plan.slots[0].start == now


def test_partial_current_slot_has_less_capacity():
    now = datetime(2026, 11, 27, 18, 10, tzinfo=TZ)
    prices = slots(datetime(2026, 11, 27, 18, 0, tzinfo=TZ), [1, 9])
    plan = p.make_plan(now, now + timedelta(minutes=20), 2.0, prices, power_kw=8.0)
    # 5 minutes left of the cheap slot: 8 kW * 5/60 h = 0.667 kWh
    assert plan.slots[0].start == datetime(2026, 11, 27, 18, 0, tzinfo=TZ)
    assert plan.active(now)
    assert plan.next_start(now) == now
    assert plan.slots[0].kwh == pytest.approx(8 * 5 / 60)
    assert plan.slots[1].price == 9


def test_infeasible_uses_all_slots():
    now = datetime(2026, 11, 27, 6, 0, tzinfo=TZ)
    prices = slots(now, [1, 2, 3, 4])
    plan = p.make_plan(now, now + timedelta(hours=1), 100.0, prices, power_kw=7.0)
    assert len(plan.slots) == 4
    assert not plan.feasible
    assert plan.energy_planned_kwh == pytest.approx(7.0)


def test_unknown_prices_used_only_when_needed():
    now = datetime(2026, 11, 27, 22, 0, tzinfo=TZ)
    midnight = datetime(2026, 11, 28, 0, 0, tzinfo=TZ)
    prices = slots(now, [1] * 8)  # 22:00-24:00 known, then nothing
    dep = datetime(2026, 11, 28, 7, 0, tzinfo=TZ)

    small = p.make_plan(now, dep, 4.0, prices, power_kw=8.0)
    assert not small.uses_unknown_prices
    assert all(s.end <= midnight for s in small.slots)

    big = p.make_plan(now, dep, 20.0, prices, power_kw=8.0)
    assert big.uses_unknown_prices
    assert big.feasible
    assert big.cost is None
    unknown = [s for s in big.slots if s.price is None]
    assert unknown[0].start == midnight  # earliest unknown first


def test_nothing_needed():
    now = datetime(2026, 11, 27, 18, 0, tzinfo=TZ)
    plan = p.make_plan(now, now + timedelta(hours=5), 0.0, slots(now, [1] * 20), 7.0)
    assert plan.slots == []
    assert plan.feasible


def test_active_and_next_start():
    now = datetime(2026, 11, 27, 18, 0, tzinfo=TZ)
    plan = p.make_plan(now, now + timedelta(hours=1), 2.0, slots(now, [3, 1, 3, 3]), 8.0)
    assert not plan.active(now)
    assert plan.next_start(now) == now + p.SLOT
    assert plan.active(now + p.SLOT + timedelta(minutes=1))


def test_next_departure():
    now = datetime(2026, 11, 27, 18, 0, tzinfo=TZ)
    assert p.next_departure(now, 7, 0) == datetime(2026, 11, 28, 7, 0, tzinfo=TZ)
    assert p.next_departure(now, 19, 30) == datetime(2026, 11, 27, 19, 30, tzinfo=TZ)


def test_next_departure_over_dst_change():
    now = datetime(2026, 10, 24, 22, 0, tzinfo=TZ)  # night before DST ends
    dep = p.next_departure(now, 7, 0)
    assert dep.hour == 7 and dep.day == 25
    assert dep.utcoffset() == timedelta(hours=1)


def test_fill_unknown_aligns_to_quarter_hours():
    now = datetime(2026, 11, 27, 18, 7, tzinfo=TZ)
    out = p.fill_unknown([], now, datetime(2026, 11, 27, 18, 40, tzinfo=TZ))
    assert [(s.start.minute, s.end.minute) for s in out] == [(7, 15), (15, 30), (30, 40)]


def test_average_per_period_flattens_each_hour():
    start = datetime(2026, 11, 28, 1, 0, tzinfo=TZ)
    got = p.average_per_period(slots(start, [0.4, 0.2, 0.2, 0.4, 1.0, 1.0, None, 1.0]), 60)
    assert [s.price for s in got[:4]] == pytest.approx([0.3] * 4)
    assert [s.price for s in got[4:]] == [1.0, 1.0, None, 1.0]


def test_average_per_period_keeps_quarters_when_billed_per_quarter():
    start = datetime(2026, 11, 28, 1, 0, tzinfo=TZ)
    raw = slots(start, [0.4, 0.2, 0.2, 0.4])
    assert p.average_per_period(raw, 15) == raw


def test_flat_prices_cover_the_span_in_quarters():
    start = datetime(2026, 11, 28, 0, 0, tzinfo=TZ)
    out = p.flat_prices(start, start + timedelta(days=2), 0.4)
    assert len(out) == 2 * 24 * 4
    assert out[0].start == start and out[-1].end == start + timedelta(days=2)
    assert {s.price for s in out} == {0.4}


def test_norgespris_charges_in_the_first_night_hours():
    # Norgespris 0.40 plus grid fee 0.231 by day (06-22), 0.116 at night.
    now = datetime(2026, 11, 28, 17, 0, tzinfo=TZ)
    fee = lambda s: 0.116 if not 6 <= s.start.hour < 22 else 0.231  # noqa: E731
    prices = [
        p.PriceSlot(s.start, s.end, s.price + fee(s))
        for s in p.flat_prices(now.replace(hour=0), now.replace(hour=0) + timedelta(days=2), 0.40)
    ]
    dep = now.replace(hour=7) + timedelta(days=1)
    plan = p.make_plan(now, dep, 20.0, prices, power_kw=6.5)
    assert plan.feasible and not plan.uses_unknown_prices
    assert plan.start == now.replace(hour=22)
    assert all(not 6 <= s.start.hour < 22 for s in plan.slots)
    assert plan.end <= dep.replace(hour=6)


def test_subsidy_makes_high_spot_hours_cheaper_on_fixed_price():
    start = datetime(2026, 11, 28, 0, 0, tzinfo=TZ)
    spot = slots(start, [0.50] * 4 + [1.77] * 4)  # hour 00: below threshold, hour 01: 1.00 above
    out = p.subsidised_fixed_prices(spot, start, start + timedelta(hours=3), 0.60, 0.77, 0.9)
    assert [round(s.price, 3) for s in out[::4]] == [0.60, -0.30, 0.60]  # 0.60 - 0.9 * 1.00; hour 02 unknown


def test_fixed_price_plan_prefers_the_expensive_spot_hour():
    # Fixed price 0.60 plus a flat grid fee: the hour with spot 1.77 nets
    # -0.30 after strømstønad, so it is used first.
    now = datetime(2026, 11, 28, 0, 0, tzinfo=TZ)
    spot = slots(now, [0.50] * 4 + [1.77] * 4 + [0.50] * 4)
    prices = p.subsidised_fixed_prices(spot, now, now + timedelta(hours=3), 0.60, 0.77, 0.9)
    plan = p.make_plan(now, now + timedelta(hours=3), 6.0, prices, power_kw=6.0)
    assert plan.start == now + timedelta(hours=1) and plan.end == now + timedelta(hours=2)


def test_subsidy_with_hourly_spot_prices_covers_every_quarter():
    start = datetime(2026, 11, 28, 0, 0, tzinfo=TZ)
    spot = [p.PriceSlot(start, start + timedelta(hours=1), 1.77)]
    out = p.subsidised_fixed_prices(spot, start, start + timedelta(hours=1), 0.60, 0.77, 0.9)
    assert [round(s.price, 3) for s in out] == [-0.30] * 4


def day_of_prices(midnight: datetime, night: float, day: float) -> list[p.PriceSlot]:
    """One day: `night` 00-06 and 22-24, `day` 06-22."""
    return slots(midnight, [night] * 24 + [day] * 64 + [night] * 8)


def test_waits_for_the_night_when_tomorrows_prices_are_not_published():
    # 09:00, departure 07:00 tomorrow. Today is known (day 0.80, night
    # 0.30); tomorrow is not. Yesterday's pattern says the coming night
    # is cheap, so the plan waits instead of charging in today's hours.
    midnight = datetime(2026, 11, 28, 0, 0, tzinfo=TZ)
    now = midnight.replace(hour=9)
    dep = midnight + timedelta(days=1, hours=7)
    plan = p.make_plan(now, dep, 24.0, day_of_prices(midnight, 0.30, 0.80), power_kw=8.0)
    # 12 slots of 2 kWh: the eight known ones 22-24, four estimated
    # after midnight. None in the day hours.
    assert plan.feasible and plan.uses_unknown_prices
    assert plan.start == midnight.replace(hour=22)
    assert all(not 6 <= s.start.hour < 22 for s in plan.slots)


def test_known_cheap_hour_today_beats_an_estimated_dearer_night():
    midnight = datetime(2026, 11, 28, 0, 0, tzinfo=TZ)
    now = midnight.replace(hour=9)
    dep = midnight + timedelta(days=1, hours=7)
    prices = day_of_prices(midnight, 0.50, 0.80)
    # 13:00-14:00 today is cheaper than any night hour
    prices = [
        p.PriceSlot(s.start, s.end, 0.10 if s.start.hour == 13 else s.price) for s in prices
    ]
    plan = p.make_plan(now, dep, 8.0, prices, power_kw=8.0)
    assert plan.start == midnight.replace(hour=13) and plan.end == midnight.replace(hour=14)
    assert not plan.uses_unknown_prices
