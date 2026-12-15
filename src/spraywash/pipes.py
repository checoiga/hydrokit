"""Pressure losses in pipes, hoses and fittings (Darcy-Weisbach)."""

from __future__ import annotations

import math
from dataclasses import dataclass, field

from spraywash.units import PA_PER_BAR, WATER_DENSITY, lpm_to_m3s


def water_viscosity(temperature_c: float) -> float:
    """Dynamic viscosity of water in Pa·s (Vogel equation, 0–100 °C)."""
    t_k = temperature_c + 273.15
    return 2.414e-5 * 10 ** (247.8 / (t_k - 140.0))


def friction_factor(reynolds: float, relative_roughness: float) -> float:
    """Darcy friction factor: laminar 64/Re, turbulent Swamee-Jain."""
    if reynolds <= 0:
        return 0.0
    if reynolds < 2300:
        return 64.0 / reynolds
    return 0.25 / math.log10(relative_roughness / 3.7 + 5.74 / reynolds**0.9) ** 2


# Absolute roughness in mm for common materials.
ROUGHNESS_MM = {
    "pvc": 0.0015,
    "stainless": 0.015,
    "galvanized": 0.15,
    "rubber_hose": 0.01,
}


@dataclass
class Pipe:
    length_m: float
    diameter_mm: float
    material: str = "pvc"
    fittings_k: float = 0.0  # sum of minor-loss coefficients
    rated_pressure_bar: float | None = None
    temperature_c: float = 20.0
    notes: list[str] = field(default_factory=list)

    def velocity(self, flow_lpm: float) -> float:
        area = math.pi * (self.diameter_mm / 1000.0) ** 2 / 4.0
        return lpm_to_m3s(flow_lpm) / area

    def loss_bar(self, flow_lpm: float) -> float:
        """Pressure loss in bar at a given flow."""
        if flow_lpm <= 0:
            return 0.0
        d = self.diameter_mm / 1000.0
        v = self.velocity(flow_lpm)
        re = WATER_DENSITY * v * d / water_viscosity(self.temperature_c)
        eps = ROUGHNESS_MM.get(self.material, 0.05) / self.diameter_mm
        f = friction_factor(re, eps)
        dynamic = WATER_DENSITY * v**2 / 2.0
        return (f * self.length_m / d + self.fittings_k) * dynamic / PA_PER_BAR
