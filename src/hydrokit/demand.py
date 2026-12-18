"""Design criteria and how consumption moves through the day.

Every number here is a made-up but plausible default, not taken from any
standard; change them in ``Criteria``.
"""

from __future__ import annotations

from dataclasses import dataclass

# Hourly consumption factors (mean 1.0): low at night, a morning peak and a
# smaller evening one.
DIURNAL = [0.45, 0.40, 0.38, 0.38, 0.45, 0.70, 1.15, 1.55, 1.60, 1.45, 1.30, 1.20,
           1.15, 1.10, 1.05, 1.00, 1.05, 1.15, 1.30, 1.40, 1.30, 1.05, 0.80, 0.60]
_mean = sum(DIURNAL) / len(DIURNAL)
DIURNAL = [f / _mean for f in DIURNAL]


@dataclass
class Criteria:
    per_capita_lpd: float = 200.0      # litres per person per day actually used
    loss_fraction: float = 0.25        # share of produced water lost to leaks
    max_day_factor: float = 1.3        # hottest day over the yearly average day
    min_pressure_m: float = 15.0       # at every junction, at every hour
    max_pressure_m: float = 50.0       # above this, pressure-reducing valves or zones
    reserve_hours: float = 2.0         # emergency/fire reserve on top of regulation
    pattern: tuple[float, ...] = tuple(DIURNAL)

    def __post_init__(self) -> None:
        if not 0 <= self.loss_fraction < 1:
            raise ValueError("loss_fraction must be in [0, 1)")
        if self.per_capita_lpd <= 0 or self.max_day_factor < 1:
            raise ValueError("per_capita_lpd > 0 and max_day_factor ≥ 1")
        if self.min_pressure_m >= self.max_pressure_m:
            raise ValueError("min pressure must be below max pressure")
        if len(self.pattern) != 24:
            raise ValueError("The daily pattern needs 24 hourly factors")

    def average_lps(self, population: float) -> float:
        """Average production: consumption plus losses."""
        return population * self.per_capita_lpd / 86400.0 / (1.0 - self.loss_fraction)

    def max_day_lps(self, population: float) -> float:
        return self.average_lps(population) * self.max_day_factor

    def factor(self, hour: float) -> float:
        """Pattern factor at a time in hours (linear between hourly values)."""
        h = hour % 24.0
        i = int(h)
        f = h - i
        p = self.pattern
        return p[i] * (1 - f) + p[(i + 1) % 24] * f

    @property
    def peak_factor(self) -> float:
        return max(self.pattern)

    def regulation_fraction(self) -> float:
        """Share of a day's volume that storage must hold to turn a constant
        supply into the hourly pattern (the mass-curve method)."""
        mean = sum(self.pattern) / 24.0
        cum = lo = hi = 0.0
        for f in self.pattern:
            cum += (mean - f) / (24.0 * mean)
            lo, hi = min(lo, cum), max(hi, cum)
        return hi - lo
