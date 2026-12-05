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


# ------------------------------------------- tie-break (thread TH-001)


def night_prices(midnight: datetime, by_hour: dict[int, float], default: float) -> list[p.PriceSlot]:
    """22:00 the evening before to 08:00, one price per hour (4 slots each)."""
    start = midnight - timedelta(hours=2)
    out = []
    for q in range(10 * 4):
        t = start + q * p.SLOT
        out.append(p.PriceSlot(t, t + p.SLOT, by_hour.get(t.hour, default)))
    return out


MID = datetime(2026, 11, 29, 0, 0, tzinfo=TZ)
NOW = MID - timedelta(hours=2)          # 22:00
DEP = MID + timedelta(hours=7)          # 07:00


def hours_of(plan):
    return sorted({s.start.hour for s in plan.slots})


def test_near_equal_prices_give_one_block_not_a_split():
    # 23 and 03 are a fraction of an øre cheaper than the rest: greedy would
    # charge 23:00 and 03:00. A single block costs only 0.5 øre/kWh more.
    prices = night_prices(MID, {23: 0.370, 3: 0.371}, 0.375)
    plan = p.make_plan(NOW, DEP, 14.0, prices, power_kw=7.0)
    # 22-23 and 23-00 cost the same; the earlier block wins.
    assert hours_of(plan) == [22, 23]
    assert plan.feasible


def test_a_real_price_difference_keeps_the_split():
    # One block would cost 10 øre/kWh more on average: above the 5 øre band.
    prices = night_prices(MID, {23: 0.30, 3: 0.30}, 0.50)
    plan = p.make_plan(NOW, DEP, 14.0, prices, power_kw=7.0)
    assert hours_of(plan) == [3, 23]


def test_the_last_hour_before_departure_is_kept_free_when_it_costs_nothing():
    # 06:00 is cheapest by a hair; greedy would use it and split the night.
    prices = night_prices(MID, {6: 0.370, 3: 0.372, 4: 0.372, 5: 0.372}, 0.40)
    plan = p.make_plan(NOW, DEP, 14.0, prices, power_kw=7.0)
    assert hours_of(plan) == [3, 4]
    assert plan.end <= DEP - timedelta(hours=1)


def test_the_last_hour_is_used_when_it_is_clearly_cheaper():
    prices = night_prices(MID, {6: 0.30}, 0.40)
    plan = p.make_plan(NOW, DEP, 7.0, prices, power_kw=7.0)
    assert hours_of(plan) == [6]


def test_flat_prices_charge_in_one_block_from_the_start():
    prices = night_prices(MID, {}, 0.374)
    plan = p.make_plan(NOW, DEP, 10.0, prices, power_kw=7.0)
    assert hours_of(plan) == [22, 23]  # earliest block, 1.4 h at full power
    assert plan.end == NOW + timedelta(hours=1, minutes=30)


def test_the_block_search_is_fast_enough_for_two_days_of_quarters():
    import time
    start = datetime(2026, 11, 29, 0, 0, tzinfo=TZ)
    prices = [p.PriceSlot(start + i * p.SLOT, start + (i + 1) * p.SLOT, 0.37 + (i % 7) * 0.0001)
              for i in range(48 * 4)]
    t0 = time.perf_counter()
    plan = p.make_plan(start, start + timedelta(hours=40), 40.0, prices, power_kw=7.0)
    assert plan.feasible
    assert time.perf_counter() - t0 < 0.5


def test_a_partly_used_first_hour_is_charged_at_its_end():
    # 22:00 is a little dearer than 23:00-04:00 and a little cheaper than
    # 05:00. The cheapest plan needs 1 kWh of 22:00: charge it at 22:45, next
    # to the block, not at 22:00 with a pause after it (Håvard, 2026-11-29).
    prices = night_prices(MID, {22: 0.337, 0: 0.290, 1: 0.314, 2: 0.314, 3: 0.313,
                                4: 0.315, 5: 0.342, 6: 0.466}, 0.313)
    plan = p.make_plan(NOW, DEP, 40.0, prices, power_kw=6.5)
    assert len(plan.slots) and plan.feasible
    assert plan.start == MID - timedelta(minutes=75)        # 22:45
    assert plan.end == MID + timedelta(hours=5)             # 05:00
    ends = [s.end for s in plan.slots]
    assert all(s.start == e for s, e in zip(plan.slots[1:], ends))  # one block
    greedy = p.make_plan(NOW, DEP, 40.0, prices, power_kw=6.5, tie_band=0, reserve=timedelta(0))
    assert plan.cost == pytest.approx(greedy.cost)          # same hours, same cost


def night_of_5_dec(hour_3: float) -> list[p.PriceSlot]:
    return night_prices(MID, {1: 0.3177, 2: 0.3150, 3: hour_3, 4: 0.3135, 5: 0.3142,
                              6: 0.4296}, 0.3469)


def test_charging_is_not_stopped_for_a_hair_cheaper_later_hour():
    # 5 Dec 2026, 03:15: charging ahead of schedule, and the 17 kWh left fit in
    # 03:30-06:00. Hour 03 cost 0.45 øre/kWh more than hour 05, so each redo
    # of the plan moved the start a quarter later and stopped the car.
    now = MID + timedelta(hours=3, minutes=15, seconds=5)
    prices = night_of_5_dec(0.3187)
    idle = p.make_plan(now, DEP, 17.0, prices, power_kw=6.82)
    assert idle.start == MID + timedelta(hours=3, minutes=30)   # not charging: wait is fine
    plan = p.make_plan(now, DEP, 17.0, prices, power_kw=6.82, charging=True)
    assert plan.start <= now and plan.feasible
    assert all(a.end == b.start for a, b in zip(plan.slots, plan.slots[1:]))
    assert plan.end <= DEP - timedelta(hours=1)


def test_charging_still_stops_for_a_real_price_difference():
    now = MID + timedelta(hours=3, minutes=15, seconds=5)
    # 13 kWh fit in 04:00-06:00; staying on through 03:15-04:00 at 0.60
    # would cost more than the 5 øre/kWh band.
    plan = p.make_plan(now, DEP, 13.0, night_of_5_dec(0.60), power_kw=6.82, charging=True)
    assert plan.start == MID + timedelta(hours=4)


def test_a_partly_used_last_hour_is_charged_at_its_start():
    prices = night_prices(MID, {0: 0.30, 1: 0.30, 2: 0.31}, 0.40)
    plan = p.make_plan(NOW, DEP, 15.0, prices, power_kw=6.5)
    # 6.5 + 6.5 + 2.0 kWh: the last 2 kWh take 02:00-02:30, right after the block
    assert plan.start == MID and plan.end == MID + timedelta(hours=2, minutes=30)
    assert all(a.end == b.start for a, b in zip(plan.slots, plan.slots[1:]))
