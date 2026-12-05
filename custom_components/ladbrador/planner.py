"""Pick the cheapest time slots that deliver the energy the car needs.

Pure Python: no Home Assistant imports, so it can be unit tested alone.
"""

from __future__ import annotations

import bisect
import math
from dataclasses import dataclass, field
from datetime import datetime, timedelta

SLOT = timedelta(minutes=15)
DAY_S = 86400


@dataclass(frozen=True)
class PriceSlot:
    """Price for one interval. `price` is None when not yet published."""

    start: datetime
    end: datetime
    price: float | None


@dataclass(frozen=True)
class PlannedSlot:
    start: datetime
    end: datetime
    price: float | None
    kwh: float


@dataclass
class Plan:
    slots: list[PlannedSlot] = field(default_factory=list)
    energy_needed_kwh: float = 0.0
    energy_planned_kwh: float = 0.0
    feasible: bool = True
    uses_unknown_prices: bool = False

    @property
    def cost(self) -> float | None:
        if not self.slots or any(s.price is None for s in self.slots):
            return None
        return sum(s.price * s.kwh for s in self.slots)

    @property
    def start(self) -> datetime | None:
        return self.slots[0].start if self.slots else None

    @property
    def end(self) -> datetime | None:
        return self.slots[-1].end if self.slots else None

    def active(self, now: datetime) -> bool:
        return any(s.start <= now < s.end for s in self.slots)

    def next_start(self, now: datetime) -> datetime | None:
        for s in self.slots:
            if s.end > now:
                return max(s.start, now)
        return None


class PriceIndex:
    """Look up the known price at a point in time."""

    def __init__(self, prices: list[PriceSlot]) -> None:
        self._slots = sorted((p for p in prices if p.price is not None), key=lambda p: p.start)
        self._starts = [p.start.timestamp() for p in self._slots]

    def at(self, ts: float) -> float | None:
        i = bisect.bisect_right(self._starts, ts) - 1
        if i < 0:
            return None
        slot = self._slots[i]
        return slot.price if ts < slot.end.timestamp() else None


def average_per_period(prices: list[PriceSlot], minutes: int) -> list[PriceSlot]:
    """Give every slot the flat mean price of its metering period.

    Households metered per hour are billed the hour's kWh times the
    arithmetic mean of its quarter prices (RME rapport 2/2025, model 1).
    Moving charging between quarters of an hour changes nothing on the
    bill, so the planner must rank quarters by their hour's mean.
    Periods are aligned to UTC multiples of `minutes`; Norway's UTC
    offset is whole hours. A period with an unknown quarter keeps the
    known quarters' mean; unknown slots stay unknown.
    """
    if minutes <= 15:
        return list(prices)
    step = minutes * 60
    sums: dict[int, list[float]] = {}
    for s in prices:
        if s.price is not None:
            sums.setdefault(int(s.start.timestamp()) // step, []).append(s.price)
    out = []
    for s in prices:
        vals = sums.get(int(s.start.timestamp()) // step)
        price = None if s.price is None or not vals else sum(vals) / len(vals)
        out.append(PriceSlot(s.start, s.end, price))
    return out


def flat_prices(start: datetime, end: datetime, price: float) -> list[PriceSlot]:
    """15-minute slots from start to end, all at the same price.

    For Norgespris and fixed-price contracts: every hour is known in
    advance, so the plan does not wait for tomorrow's spot prices.
    """
    out = []
    t = start
    while t < end:
        out.append(PriceSlot(t, t + SLOT, price))
        t += SLOT
    return out


def subsidised_fixed_prices(
    spot: list[PriceSlot],
    start: datetime,
    end: datetime,
    fixed: float,
    threshold: float,
    rate: float,
) -> list[PriceSlot]:
    """Net energy price on a fixed-price contract with strømstønad.

    You pay the fixed price, and the state pays back `rate` of the spot
    price above `threshold` in each hour, whatever your contract. So an
    hour with a high spot price is cheaper. `spot` should hold hourly
    means (see average_per_period). Slots without a known spot price get
    no subsidy: the fixed price is the most they can cost.
    """
    index = PriceIndex(spot)
    out = []
    for s in flat_prices(start, end, fixed):
        sp = index.at(s.start.timestamp())
        back = rate * max(0.0, sp - threshold) if sp is not None else 0.0
        out.append(PriceSlot(s.start, s.end, fixed - back))
    return out


def next_departure(now: datetime, hour: int, minute: int) -> datetime:
    """Next occurrence of hh:mm after now, in now's timezone."""
    dep = now.replace(hour=hour, minute=minute, second=0, microsecond=0)
    if dep <= now:
        dep = (dep + timedelta(days=1)).replace(hour=hour, minute=minute)
    return dep


def fill_unknown(
    prices: list[PriceSlot], now: datetime, departure: datetime
) -> list[PriceSlot]:
    """Return slots covering [now, departure): known prices plus
    15-minute slots with price None where no price is published."""
    known = sorted(
        (p for p in prices if p.end > now and p.start < departure),
        key=lambda p: p.start,
    )
    out: list[PriceSlot] = []
    cursor = now
    for p in known:
        while cursor < p.start:
            end = min(_slot_end(cursor), p.start, departure)
            out.append(PriceSlot(cursor, end, None))
            cursor = end
        out.append(p)
        cursor = max(cursor, p.end)
    while cursor < departure:
        end = min(_slot_end(cursor), departure)
        out.append(PriceSlot(cursor, end, None))
        cursor = end
    return out


def _slot_end(t: datetime) -> datetime:
    """End of the 15-minute slot containing t."""
    base = t.replace(second=0, microsecond=0)
    minute = (base.minute // 15 + 1) * 15
    return base.replace(minute=0) + timedelta(minutes=minute)


# When the cheapest slots are split into several blocks, or use the last
# hour before departure, a single block that costs at most this much more
# per kWh is chosen instead (NOK/kWh). Starting charging on a pack that has
# cooled during a long pause can cost extra energy for heating it (measured
# +2.5 kWh for one charge after a night at -20 C, LUT 2021), and a car may
# fail to resume after a pause. On nights with nearly flat prices, a split
# saves next to nothing.
# Default; set per installation in the options (CONF_TIE_BAND).
TIE_BAND = 0.05
# Keep this last stretch before departure free when it costs nothing: room
# to catch up if charging was held back.
# Default; set per installation in the options (CONF_RESERVE_MINUTES).
RESERVE = timedelta(hours=1)


def make_plan(
    now: datetime,
    departure: datetime,
    energy_needed_kwh: float,
    prices: list[PriceSlot],
    power_kw: float,
    tie_band: float = TIE_BAND,
    reserve: timedelta = RESERVE,
    charging: bool = False,
) -> Plan:
    """Choose slots between now and departure.

    Slots are used cheapest first (earlier wins a tie). A slot without a
    published price is ranked by the price at the same time the day
    before, if `prices` holds it: tomorrow's prices arrive around 13:00,
    and the coming night is usually cheaper than the hours known today.
    Slots with no price and no estimate are used last, earliest first.
    The plan is redone when prices arrive.

    Tie-break: if the cheapest choice is split into more than one block,
    or runs into the last `reserve` before departure, a single contiguous
    block is used instead when it costs at most `tie_band` more per kWh.
    Blocks that leave the reserve free come first, then the cheapest,
    then the earliest. The charging current is never lowered to spread
    the energy: a car awake at low current loses more.

    `charging`: the car is charging (or did a moment ago). A plan that
    starts later than now would then stop it, so it counts as a split too,
    and a block that keeps charging now wins within the band. The plan is
    redone as charging goes on; without this, each redo could move the
    start a quarter later whenever a later hour is a hair cheaper.
    """
    plan = Plan(energy_needed_kwh=max(0.0, energy_needed_kwh))
    if plan.energy_needed_kwh <= 0 or power_kw <= 0 or departure <= now:
        plan.feasible = plan.energy_needed_kwh <= 0
        return plan

    slots = fill_unknown(prices, now, departure)

    def usable_hours(s: PriceSlot) -> float:
        start = max(s.start, now)
        end = min(s.end, departure)
        return max(0.0, (end - start).total_seconds() / 3600)

    index = PriceIndex(prices)

    def ranked_price(s: PriceSlot) -> float | None:
        if s.price is not None:
            return s.price
        return index.at(s.start.timestamp() - DAY_S)

    def rank(s: PriceSlot) -> tuple[float, datetime]:
        price = ranked_price(s)
        return (math.inf if price is None else price, s.start)

    def fill(order: list[PriceSlot]) -> tuple[list[PlannedSlot], float]:
        chosen: list[PlannedSlot] = []
        remaining = plan.energy_needed_kwh
        for s in order:
            if remaining <= 1e-9:
                break
            cap = power_kw * usable_hours(s)
            if cap <= 0:
                continue
            kwh = min(cap, remaining)
            # Keep the slot's real start: clipping it to `now` would make the
            # running slot look like it starts a moment in the future.
            chosen.append(PlannedSlot(s.start, min(s.end, departure), s.price, kwh))
            remaining -= kwh
        return chosen, remaining

    def cost(chosen: list[PlannedSlot]) -> float:
        total = 0.0
        for c in chosen:
            price = c.price if c.price is not None else index.at(c.start.timestamp() - DAY_S)
            if price is None:
                return math.inf
            total += price * c.kwh
        return total

    def blocks(chosen: list[PlannedSlot]) -> int:
        ordered = sorted(chosen, key=lambda c: c.start)
        return sum(1 for i, c in enumerate(ordered) if i == 0 or c.start > ordered[i - 1].end)

    in_reserve = lambda chosen: max(c.end for c in chosen) > departure - reserve  # noqa: E731
    # Planned slots keep their real start, so the running slot starts at or before now.
    stops_now = lambda chosen: charging and min(c.start for c in chosen) > now  # noqa: E731

    timeline = sorted(slots, key=lambda s: s.start)

    def compact(chosen: list[PlannedSlot]) -> list[PlannedSlot] | None:
        """Same hours and energy per hour, packed into one block.

        All quarters of an hour cost the same (billed per hour), so the
        energy of a partly used first hour goes at the end of that hour and
        the energy of a partly used last hour at its start. Only when the
        hours are consecutive and every hour between first and last is
        fully used; otherwise None.
        """
        per_hour: dict[int, float] = {}
        for c in chosen:
            key = int(c.start.timestamp()) // 3600
            per_hour[key] = per_hour.get(key, 0.0) + c.kwh
        hours = sorted(per_hour)
        if hours != list(range(hours[0], hours[-1] + 1)):
            return None
        in_hour: dict[int, list[PriceSlot]] = {}
        for s in timeline:
            if usable_hours(s) > 0:
                in_hour.setdefault(int(s.start.timestamp()) // 3600, []).append(s)
        packed: list[PlannedSlot] = []
        for n, h in enumerate(hours):
            hour_slots = in_hour.get(h, [])
            if len({ranked_price(s) for s in hour_slots}) > 1:
                return None  # quarters priced apart (15-minute billing): keep as is
            capacity = sum(power_kw * usable_hours(s) for s in hour_slots)
            if 0 < n < len(hours) - 1 and per_hour[h] < capacity - 1e-6:
                return None  # a gap inside the block
            # First hour: fill from its end; otherwise from its start.
            order = list(reversed(hour_slots)) if n == 0 and len(hours) > 1 else hour_slots
            left = per_hour[h]
            for s in order:
                if left <= 1e-9:
                    break
                kwh = min(power_kw * usable_hours(s), left)
                packed.append(PlannedSlot(s.start, min(s.end, departure), s.price, kwh))
                left -= kwh
        return packed if blocks(packed) == 1 else None

    chosen, remaining = fill(sorted(slots, key=rank))
    if remaining <= 1e-6 and chosen and blocks(chosen) > 1:
        chosen = compact(chosen) or chosen
    if remaining <= 1e-6 and chosen and (blocks(chosen) > 1 or in_reserve(chosen) or stops_now(chosen)):
        limit = cost(chosen) + tie_band * plan.energy_needed_kwh
        best = None
        for i in range(len(timeline)):
            run: list[PriceSlot] = []
            capacity = 0.0
            for s in timeline[i:]:
                if run and s.start > run[-1].end:
                    break  # a gap in the price data: not contiguous
                run.append(s)
                capacity += power_kw * usable_hours(s)
                if capacity < plan.energy_needed_kwh - 1e-9:
                    continue
                cand, left = fill(run)
                if left <= 1e-6:
                    c = cost(cand)
                    if c <= limit + 1e-9:
                        key = (in_reserve(cand), stops_now(cand), c, cand[0].start)
                        if best is None or key < best[0]:
                            best = (key, cand)
                    break
        if best is not None:
            chosen = best[1]

    plan.uses_unknown_prices = any(c.price is None for c in chosen)
    plan.slots = sorted(chosen, key=lambda s: s.start)
    plan.energy_planned_kwh = plan.energy_needed_kwh - max(0.0, remaining)
    plan.feasible = remaining <= 1e-6
    return plan
