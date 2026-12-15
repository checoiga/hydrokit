"""Chlorination of drinking water: dose, product consumption, dosing pump and
contact tank.

Dose = chlorine demand + free residual wanted at the outlet. When the demand
has not been measured it is estimated from what the chlorine has to oxidise:

* Fe²⁺ → Fe³⁺   0.64 mg Cl2 per mg Fe
* Mn²⁺ → Mn⁴⁺   1.29 mg Cl2 per mg Mn
* plus a base demand for organics and microorganisms (default 0.5 mg/L)

A jar test (dose versus residual after the contact time) is the real answer.

Contact time follows from a CT target (mg·min/L): for free chlorine at pH < 8
a common rule is at least 0.5 mg/L for 30 min (CT = 15). The tank volume is
Q · t / T10-factor, where the factor accounts for short-circuiting:
unbaffled 0.1, poor 0.3, average 0.5, superior 0.7, pipe flow 1.0.
"""

from __future__ import annotations

from dataclasses import dataclass

FE_CL2_RATIO = 0.64
MN_CL2_RATIO = 1.29

# Available chlorine of common products.
LIQUID_G_PER_L = {"sodium hypochlorite 13%": 130.0, "sodium hypochlorite 10%": 100.0}
SOLID_FRACTION = {"calcium hypochlorite 65%": 0.65, "trichloroisocyanuric acid 90%": 0.90}

BAFFLING = {"unbaffled": 0.1, "poor": 0.3, "average": 0.5, "superior": 0.7, "pipe": 1.0}


def estimated_demand(iron: float = 0.0, manganese: float = 0.0, base: float = 0.5) -> float:
    """Chlorine demand in mg/L estimated from Fe²⁺, Mn²⁺ and a base demand."""
    if min(iron, manganese, base) < 0:
        raise ValueError("Concentrations must not be negative")
    return FE_CL2_RATIO * iron + MN_CL2_RATIO * manganese + base


@dataclass
class ChlorinationDesign:
    dose_mg_l: float
    chlorine_kg_day: float
    product: str
    product_per_day: float  # L/day for liquids, kg/day for solids
    product_unit: str
    dosing_pump_l_h: float | None
    contact_volume_m3: float
    contact_minutes: float
    ct: float


def design(
    flow_m3h: float,
    hours_per_day: float = 24.0,
    demand_mg_l: float = 0.5,
    residual_mg_l: float = 1.0,
    product: str = "sodium hypochlorite 13%",
    solution_dilution: float = 1.0,
    ct_target: float = 15.0,
    baffling: str = "poor",
) -> ChlorinationDesign:
    """Size chlorination for a flow.

    solution_dilution: product diluted 1:n in the day tank before the dosing
    pump (1 = neat product). The dosing pump runs while the well pump runs.
    """
    if flow_m3h <= 0 or residual_mg_l <= 0:
        raise ValueError("Flow and residual must be positive")
    if baffling not in BAFFLING:
        raise ValueError(f"Baffling must be one of {sorted(BAFFLING)}")
    dose = demand_mg_l + residual_mg_l
    m3_day = flow_m3h * hours_per_day
    g_day = dose * m3_day  # mg/L · m³ = g
    if product in LIQUID_G_PER_L:
        per_day = g_day / LIQUID_G_PER_L[product]
        unit = "L/day"
        pump = per_day * solution_dilution / hours_per_day
    elif product in SOLID_FRACTION:
        per_day = g_day / SOLID_FRACTION[product] / 1000.0
        unit = "kg/day"
        pump = None
    else:
        raise ValueError(f"Unknown product {product!r}")
    minutes = ct_target / residual_mg_l
    volume = flow_m3h * minutes / 60.0 / BAFFLING[baffling]
    return ChlorinationDesign(
        dose_mg_l=dose,
        chlorine_kg_day=g_day / 1000.0,
        product=product,
        product_per_day=per_day,
        product_unit=unit,
        dosing_pump_l_h=pump,
        contact_volume_m3=volume,
        contact_minutes=minutes,
        ct=residual_mg_l * minutes,
    )


def blend_fraction(raw: float, treated: float, target: float) -> float:
    """Fraction of the flow that must go through a treatment (RO, softener)
    so that the blend meets target: x = (raw − target) / (raw − treated)."""
    if raw <= target:
        return 0.0
    if treated >= target:
        return 1.0
    return min(1.0, (raw - target) / (raw - treated))


