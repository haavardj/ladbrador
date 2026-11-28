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


def make_plan(
    now: datetime,
    departure: datetime,
    energy_needed_kwh: float,
    prices: list[PriceSlot],
    power_kw: float,
) -> Plan:
    """Choose slots between now and departure.

    Slots are used cheapest first (earlier wins a tie). A slot without a
    published price is ranked by the price at the same time the day
    before, if `prices` holds it: tomorrow's prices arrive around 13:00,
    and the coming night is usually cheaper than the hours known today.
    Slots with no price and no estimate are used last, earliest first.
    The plan is redone when prices arrive.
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

    def rank(s: PriceSlot) -> tuple[float, datetime]:
        price = s.price
        if price is None:
            price = index.at(s.start.timestamp() - DAY_S)
        return (math.inf if price is None else price, s.start)

    chosen: list[PlannedSlot] = []
    remaining = plan.energy_needed_kwh
    for s in sorted(slots, key=rank):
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
        if s.price is None:
            plan.uses_unknown_prices = True

    plan.slots = sorted(chosen, key=lambda s: s.start)
    plan.energy_planned_kwh = plan.energy_needed_kwh - max(0.0, remaining)
    plan.feasible = remaining <= 1e-6
    return plan
