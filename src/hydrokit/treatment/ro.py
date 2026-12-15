"""Reverse osmosis projection: mass balance, concentrate scaling and element count.

A first-pass model for sizing and for choosing the recovery, not a replacement
for the membrane maker's projection software:

* Salt passage is applied to the log-mean concentration on the feed side,
  c̄ = c_f · ln(1/(1−r)) / r, so permeate TDS rises with recovery.
* The concentrate follows from the mass balance.
* The concentrate keeps the feed pH. In reality it rises slightly because CO2
  passes the membrane, so the concentrate LSI here is somewhat optimistic.
"""

from __future__ import annotations

import math
from dataclasses import dataclass, field

from hydrokit.treatment.analysis import WaterAnalysis
from hydrokit.treatment.scaling import langelier_or_none, silica_solubility

# Active area of common spiral-wound elements, m².
ELEMENT_AREA_M2 = {"4040": 7.9, "8040": 37.2}


@dataclass
class ScalingLimits:
    """Concentrate limits. Defaults are typical; follow the antiscalant supplier."""

    max_lsi: float = 0.0  # no antiscalant
    max_silica_saturation: float = 1.0  # fraction of solubility

    @classmethod
    def with_antiscalant(cls) -> "ScalingLimits":
        return cls(max_lsi=1.8, max_silica_saturation=1.5)


@dataclass
class ROProjection:
    recovery: float
    permeate_m3h: float
    feed_m3h: float
    concentrate_m3h: float
    permeate_tds: float
    concentrate_tds: float
    concentration_factor: float
    concentrate_lsi: float
    concentrate_silica: float
    silica_saturation: float
    elements: int
    element_model: str
    flux_lmh: float
    warnings: list[str] = field(default_factory=list)


def log_mean_factor(recovery: float) -> float:
    """c̄ / c_feed = ln(1/(1−r)) / r."""
    if not 0 < recovery < 1:
        raise ValueError("Recovery must be between 0 and 1")
    return math.log(1.0 / (1.0 - recovery)) / recovery


def concentration_factor(recovery: float, salt_rejection: float) -> float:
    """Concentrate / feed concentration from the mass balance."""
    permeate_ratio = (1.0 - salt_rejection) * log_mean_factor(recovery)
    return (1.0 - recovery * permeate_ratio) / (1.0 - recovery)


def project(
    water: WaterAnalysis,
    permeate_m3h: float,
    recovery: float = 0.75,
    salt_rejection: float = 0.99,
    design_flux_lmh: float = 17.0,
    element_model: str = "auto",
    limits: ScalingLimits | None = None,
) -> ROProjection:
    """Project an RO unit for a feed water.

    design_flux_lmh: average permeate flux; about 15–20 L/m²·h for well water,
    lower for surface water.
    element_model: "4040", "8040" or "auto".
    """
    if permeate_m3h <= 0:
        raise ValueError("Permeate flow must be positive")
    if not 0 < salt_rejection < 1:
        raise ValueError("Salt rejection must be between 0 and 1")
    limits = limits or ScalingLimits()
    if element_model == "auto":
        # 4040 for small units; 8040 once more than six 4040s would be needed
        n_4040 = math.ceil(permeate_m3h * 1000.0 / (design_flux_lmh * ELEMENT_AREA_M2["4040"]))
        element_model = "4040" if n_4040 <= 6 else "8040"
    area = ELEMENT_AREA_M2[element_model]

    cf = concentration_factor(recovery, salt_rejection)
    conc = water.scaled(cf, f"{water.name} concentrate")
    feed_tds = water.tds
    lsi = langelier_or_none(conc)
    sat = conc.silica / silica_solubility(water.temperature_c) if water.silica else 0.0
    elements = math.ceil(permeate_m3h * 1000.0 / (design_flux_lmh * area))
    actual_flux = permeate_m3h * 1000.0 / (elements * area)

    warnings: list[str] = []
    if lsi > limits.max_lsi:
        warnings.append(
            f"Concentrate LSI {lsi:+.2f} exceeds {limits.max_lsi:+.1f}: lower the recovery, "
            "add antiscalant or soften/acidify the feed."
        )
    if sat > limits.max_silica_saturation:
        warnings.append(
            f"Concentrate silica at {sat:.0%} of saturation (limit {limits.max_silica_saturation:.0%})."
        )
    if water.free_chlorine > 0.1:
        warnings.append("Free chlorine in the feed destroys polyamide membranes: dechlorinate first.")

    return ROProjection(
        recovery=recovery,
        permeate_m3h=permeate_m3h,
        feed_m3h=permeate_m3h / recovery,
        concentrate_m3h=permeate_m3h / recovery - permeate_m3h,
        permeate_tds=feed_tds * (1.0 - salt_rejection) * log_mean_factor(recovery),
        concentrate_tds=feed_tds * cf,
        concentration_factor=cf,
        concentrate_lsi=lsi,
        concentrate_silica=conc.silica,
        silica_saturation=sat,
        elements=elements,
        element_model=element_model,
        flux_lmh=actual_flux,
        warnings=warnings,
    )


def max_recovery(
    water: WaterAnalysis,
    salt_rejection: float = 0.99,
    limits: ScalingLimits | None = None,
    upper: float = 0.90,
) -> float:
    """Highest recovery (to 0.5 %) whose concentrate respects the scaling limits."""
    limits = limits or ScalingLimits()

    def ok(r: float) -> bool:
        conc = water.scaled(concentration_factor(r, salt_rejection))
        if langelier_or_none(conc) > limits.max_lsi:
            return False
        if water.silica and conc.silica / silica_solubility(water.temperature_c) > limits.max_silica_saturation:
            return False
        return True

    r = 0.30
    if not ok(r):
        return 0.0
    while r + 0.005 <= upper and ok(r + 0.005):
        r += 0.005
    return round(r, 3)
