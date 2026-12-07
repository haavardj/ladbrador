"""Learn how much grid energy one percent of the car's battery takes.

The configured capacity and efficiency give a first value. Each charging
session then measures it: the energy the charger delivered against the
battery readings it moved. The figure includes charging losses, battery
heating and the battery's wear, without telling them apart.

The battery sensor belongs to one car, so a session counts only when
that sensor rises while the charger charges. Another car on the same
charger does not move it.
"""

from __future__ import annotations

from statistics import median

# A session must move the battery this many percent to count. The
# readings come in whole percent and some minutes late, so short spans
# are too noisy.
MIN_SPAN = 10
# Readings outside this range are left out: the car charges slower near
# full and may heat the battery when it is nearly empty.
SOC_RANGE = (10.0, 90.0)
# A session's figure must lie within this factor of the configured one.
PLAUSIBLE = (0.6, 1.5)
# Sessions kept, and needed before the learned figure is used.
KEEP = 10
MIN_SESSIONS = 2


class SessionTrace:
    """Battery readings in one session, each with the energy the charger
    had delivered when it came."""

    def __init__(self) -> None:
        self.points: list[tuple[float, float]] = []
        self.closed = False

    def step(self, old_soc: float, new_soc: float, kwh: float) -> None:
        """The battery reading changed from old_soc to new_soc while the
        charger had delivered kwh in this session."""
        if self.closed:
            return
        if new_soc < old_soc:
            # The car used energy (heating the cabin after charging, a
            # reading corrected). Keep a measurement that is complete;
            # otherwise start over.
            if self.kwh_per_percent() is not None:
                self.closed = True
            else:
                self.points.clear()
            return
        lo, hi = SOC_RANGE
        if lo <= new_soc <= hi:
            self.points.append((new_soc, kwh))

    def kwh_per_percent(self) -> float | None:
        """Grid kWh per percent, the least-squares slope of energy against
        battery reading, or None if the session moved too little."""
        pts = self.points
        if len(pts) < 3 or pts[-1][0] - pts[0][0] < MIN_SPAN:
            return None
        n = len(pts)
        mean_s = sum(s for s, _ in pts) / n
        mean_k = sum(k for _, k in pts) / n
        var = sum((s - mean_s) ** 2 for s, _ in pts)
        if var <= 0:
            return None
        return sum((s - mean_s) * (k - mean_k) for s, k in pts) / var


class EnergyPerPercent:
    """Learned grid kWh per percent for one car (one battery sensor)."""

    def __init__(self, configured: float, soc_sensor: str | None) -> None:
        self.configured = configured
        self.soc_sensor = soc_sensor
        self.samples: list[float] = []

    def load(self, data: dict | None) -> None:
        """Restore stored samples, unless they belong to another sensor."""
        if not data or data.get("soc_sensor") != self.soc_sensor:
            return
        self.samples = [float(x) for x in data.get("samples", [])][-KEEP:]

    def dump(self) -> dict:
        return {"soc_sensor": self.soc_sensor, "samples": self.samples}

    def add(self, value: float | None) -> bool:
        """Add one session's figure. Returns True if it was kept."""
        if value is None:
            return False
        lo, hi = PLAUSIBLE
        if not lo * self.configured <= value <= hi * self.configured:
            return False
        self.samples = [*self.samples, value][-KEEP:]
        return True

    @property
    def learned(self) -> float | None:
        if len(self.samples) < MIN_SESSIONS:
            return None
        return median(self.samples)
