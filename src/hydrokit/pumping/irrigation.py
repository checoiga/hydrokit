"""Sprinkler irrigation laterals.

A lateral feeds N equally spaced sprinklers. Because the flow drops along the
pipe, its friction is that of the full flow times Christiansen's factor

    F = 1/(m+1) + 1/(2N) + √(m−1)/(6N²)     (first outlet one spacing from the inlet)

with m = 1.852 for Hazen-Williams (2 for Darcy-Weisbach).

Inlet pressure for a lateral whose average sprinkler pressure is Pa
(Keller and Bliesner):

    P_inlet = Pa + ¾·hf + ½·Δz       (Δz > 0 when the lateral runs uphill)

and the usual design rule keeps the pressure difference along the lateral
within 20 % of Pa, which holds the flow variation near 10 %.
"""

from __future__ import annotations

import math
from dataclasses import dataclass

from hydrokit.hydraulics.pipes import HAZEN_WILLIAMS_C, hazen_williams_loss_m

BAR_PER_M = 0.0979  # bar per metre of water at 20 °C


@dataclass(frozen=True)
class Sprinkler:
    """A sprinkler or emitter, Q = K·√P, from one catalogue point."""

    name: str
    flow_lpm: float
    pressure_bar: float

    @property
    def k(self) -> float:
        return self.flow_lpm / math.sqrt(self.pressure_bar)

    def flow(self, pressure_bar: float) -> float:
        return self.k * math.sqrt(max(pressure_bar, 0.0))


def christiansen_factor(outlets: int, exponent: float = 1.852) -> float:
    if outlets < 1:
        raise ValueError("A lateral needs at least one outlet")
    m, n = exponent, outlets
    return 1 / (m + 1) + 1 / (2 * n) + math.sqrt(m - 1) / (6 * n * n)


@dataclass
class LateralResult:
    sprinklers: int
    flow_lpm: float
    friction_m: float
    friction_bar: float
    inlet_pressure_bar: float
    pressure_variation: float  # (max − min)/average, fraction
    velocity_m_s: float
    ok: bool


def lateral(
    sprinkler: Sprinkler,
    count: int,
    spacing_m: float,
    diameter_mm: float,
    material: str = "pvc",
    elevation_change_m: float = 0.0,
    c: float | None = None,
) -> LateralResult:
    """Hydraulics of one lateral working at the sprinkler's catalogue pressure."""
    if count < 1 or spacing_m <= 0 or diameter_mm <= 0:
        raise ValueError("Count, spacing and diameter must be positive")
    c = c or HAZEN_WILLIAMS_C.get(material, 140)
    q = sprinkler.flow_lpm * count
    length = spacing_m * count
    hf = hazen_williams_loss_m(q, diameter_mm, length, c) * christiansen_factor(count)
    hf_bar = hf * BAR_PER_M
    dz_bar = elevation_change_m * BAR_PER_M
    pa = sprinkler.pressure_bar
    inlet = pa + 0.75 * hf_bar + 0.5 * dz_bar
    variation = abs(hf_bar + dz_bar) / pa
    area = math.pi * (diameter_mm / 1000.0) ** 2 / 4.0
    velocity = q / 60000.0 / area
    return LateralResult(
        sprinklers=count,
        flow_lpm=q,
        friction_m=hf,
        friction_bar=hf_bar,
        inlet_pressure_bar=inlet,
        pressure_variation=variation,
        velocity_m_s=velocity,
        ok=variation <= 0.20,
    )


def smallest_diameter(
    sprinkler: Sprinkler,
    count: int,
    spacing_m: float,
    diameters_mm: list[float],
    material: str = "pvc",
    elevation_change_m: float = 0.0,
) -> tuple[float, LateralResult]:
    """Smallest diameter in the list whose lateral meets the 20 % rule."""
    for d in sorted(diameters_mm):
        res = lateral(sprinkler, count, spacing_m, d, material, elevation_change_m)
        if res.ok:
            return d, res
    raise ValueError("No diameter in the list meets the 20 % rule: shorten or split the lateral")
