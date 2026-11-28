"""Count the household's energy in the current metering period.

Pure Python: no Home Assistant imports, so it can be unit tested alone.

Integrates a grid power sensor (W). A sensor holds its value until the
next update, so each value counts from its own timestamp to the next one
(left Riemann sum). A reading that spans a period boundary is split
between the two periods.
"""

from __future__ import annotations

from datetime import datetime, timedelta


class PeriodMeter:
    def __init__(self, period: timedelta) -> None:
        self.period_s = int(period.total_seconds())
        self.start_ts: float | None = None  # start of the current period
        self.covered_from: float | None = None  # counted from here to last_ts
        self.last_ts: float | None = None
        self.last_w: float | None = None
        self.kwh = 0.0

    def _floor(self, ts: float) -> float:
        # Floors in UTC. Correct for 15- and 60-minute periods in any time
        # zone whose offset is a whole number of hours (all of Europe).
        return ts - ts % self.period_s

    @property
    def complete(self) -> bool:
        """True when the count covers the whole period so far."""
        return self.covered_from is not None and self.covered_from <= self.start_ts

    def _advance(self, ts: float) -> None:
        if self.last_ts is None:
            self.start_ts = self._floor(ts)
            self.last_ts = ts
            self.covered_from = None  # set by add() once a value arrives
            return
        if ts <= self.last_ts:
            return
        while ts >= self.start_ts + self.period_s:
            end = self.start_ts + self.period_s
            self._count(end)
            self.start_ts, self.kwh = end, 0.0
            self.covered_from = end if self.last_w is not None else None
        self._count(ts)
        if self.covered_from is None and self.last_w is not None:
            self.covered_from = ts

    def _count(self, ts: float) -> None:
        if self.last_w is not None:
            self.kwh += self.last_w * (ts - self.last_ts) / 3_600_000
        self.last_ts = ts

    def add(self, when: datetime, watts: float | None) -> None:
        """A new reading. None (unavailable) keeps the last known value."""
        self._advance(when.timestamp())
        if watts is not None:
            if self.covered_from is None:
                self.covered_from = self.last_ts
            self.last_w = max(0.0, watts)

    def seed(self, samples: list[tuple[datetime, float | None]], now: datetime) -> None:
        """Start over from readings since the period start (e.g. history).
        The first sample should be the state at the period start."""
        self.start_ts = self.covered_from = self.last_ts = self.last_w = None
        self.kwh = 0.0
        start = self._floor(now.timestamp())
        for when, watts in sorted(samples, key=lambda s: s[0]):
            self.add(datetime.fromtimestamp(max(when.timestamp(), start), when.tzinfo), watts)
        if self.last_ts is None:
            self.start_ts = start
            self.last_ts = now.timestamp()

    def used_kwh(self, now: datetime) -> float:
        """Energy so far in the period that contains now."""
        self._advance(now.timestamp())
        return self.kwh

    def fill_missing_start(self) -> None:
        """Without history, assume the current load also ran from the
        period start until counting began. Errs high, which is safe."""
        if self.complete or self.last_w is None or self.covered_from is None:
            return
        self.kwh += self.last_w * (self.covered_from - self.start_ts) / 3_600_000
        self.covered_from = self.start_ts
