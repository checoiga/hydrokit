"""Pump curves: head in metres against flow in L/s.

Catalogue curves are published in L/min; ``PumpCurve.from_head`` takes them
that way and converts. The network solver needs a smooth curve, so every
curve can also be fitted to H = h0 − r·Q² (least squares over its points),
which is how the pump enters the hydraulic equations.
"""

from __future__ import annotations

import bisect
import math
from collections.abc import Sequence
from dataclasses import dataclass

from hydrokit import water
from hydrokit.units import G, PA_PER_BAR


@dataclass
class PumpCurve:
    """points: (flow L/s, head m) with increasing flow and non-increasing head."""

    name: str
    points: Sequence[tuple[float, float]]
    best_efficiency: float = 0.75
    best_flow_lps: float | None = None  # flow at best efficiency; middle of the curve if unknown

    def __post_init__(self) -> None:
        pts = sorted((float(q), float(h)) for q, h in self.points)
        if len(pts) < 2:
            raise ValueError("A pump curve needs at least two points")
        for (q0, h0), (q1, h1) in zip(pts, pts[1:]):
            if q1 <= q0:
                raise ValueError("Flows in a pump curve must be distinct")
            if h1 > h0 + 1e-9:
                raise ValueError("Head must not rise with flow in a pump curve")
        if not 0 < self.best_efficiency <= 1:
            raise ValueError("Best efficiency must be in (0, 1]")
        self.points = pts

    @classmethod
    def from_head(cls, name: str, points_lpm: Sequence[tuple[float, float]], **kw) -> "PumpCurve":
        """Build from (flow L/min, head m) pairs, as catalogues publish them."""
        return cls(name, [(q / 60.0, h) for q, h in points_lpm], **kw)

    @property
    def max_flow(self) -> float:
        return self.points[-1][0]

    @property
    def shutoff_head(self) -> float:
        return self.points[0][1]

    def head(self, flow_lps: float) -> float:
        xs = [p[0] for p in self.points]
        i = bisect.bisect_left(xs, flow_lps)
        if i <= 0:
            return self.points[0][1]
        if i >= len(xs):
            return self.points[-1][1]
        (q0, h0), (q1, h1) = self.points[i - 1], self.points[i]
        return h0 + (h1 - h0) * (flow_lps - q0) / (q1 - q0)

    def quadratic(self) -> tuple[float, float]:
        """(h0, r) of H = h0 − r·Q² (Q in L/s) fitted by least squares."""
        n = len(self.points)
        sx = sum(q * q for q, _ in self.points)
        sxx = sum(q**4 for q, _ in self.points)
        sy = sum(h for _, h in self.points)
        sxy = sum(q * q * h for q, h in self.points)
        det = n * sxx - sx * sx
        if det <= 0:
            return self.shutoff_head, 0.0
        h0 = (sy * sxx - sx * sxy) / det
        slope = (n * sxy - sx * sy) / det
        return h0, max(-slope, 1e-12)

    def efficiency(self, flow_lps: float) -> float:
        """Parabola through zero flow with its top at the best-efficiency flow."""
        qb = self.best_flow_lps or 0.6 * self.max_flow
        x = flow_lps / qb
        return max(self.best_efficiency * (2 * x - x * x), 0.05)


def affinity(curve: PumpCurve, speed_ratio: float, name: str | None = None) -> PumpCurve:
    """Same pump at another speed: Q ∝ n, H ∝ n²."""
    if speed_ratio <= 0:
        raise ValueError("Speed ratio must be positive")
    qb = curve.best_flow_lps * speed_ratio if curve.best_flow_lps else None
    return PumpCurve(name or f"{curve.name} at {speed_ratio:.0%} speed",
                     [(q * speed_ratio, h * speed_ratio**2) for q, h in curve.points],
                     curve.best_efficiency, qb)


def in_parallel(name: str, curve: PumpCurve, count: int) -> PumpCurve:
    """count identical pumps in parallel: flows add at each head."""
    if count < 1:
        raise ValueError("At least one pump")
    qb = curve.best_flow_lps * count if curve.best_flow_lps else None
    return PumpCurve(name, [(q * count, h) for q, h in curve.points], curve.best_efficiency, qb)


def in_series(name: str, curve: PumpCurve, count: int) -> PumpCurve:
    """count identical pumps in series: heads add at each flow."""
    if count < 1:
        raise ValueError("At least one pump")
    return PumpCurve(name, [(q, h * count) for q, h in curve.points], curve.best_efficiency, curve.best_flow_lps)


def atmospheric_pressure_bar(altitude_m: float) -> float:
    """Standard-atmosphere pressure at an altitude (barometric formula)."""
    return 1.01325 * (1 - 2.25577e-5 * altitude_m) ** 5.25588


def npsh_available_m(altitude_m: float, static_suction_head_m: float, suction_loss_m: float,
                     temperature_c: float = 20.0) -> float:
    """NPSH available for a pump fed from an open tank (static head negative for a lift)."""
    to_m = PA_PER_BAR / (water.density(temperature_c) * G)
    return ((atmospheric_pressure_bar(altitude_m) - water.vapor_pressure_bar(temperature_c)) * to_m
            + static_suction_head_m - suction_loss_m)


def pipe_velocity(flow_lps: float, diameter_mm: float) -> float:
    return flow_lps / 1000.0 / (math.pi * (diameter_mm / 1000.0) ** 2 / 4.0)
