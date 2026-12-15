"""Drinking-water limits used as default targets.

NOM-127-SSA1-2021 (Mexico, "Agua para uso y consumo humano. Límites
permisibles de la calidad del agua", DOF 2 May 2022). Only the parameters
this package works with are listed. Always check the official text: limits
change and other parameters (metals, microbiology, by-products) also apply.
"""

from __future__ import annotations

from dataclasses import dataclass

NITRATE_N_TO_NO3 = 62.00 / 14.007  # mg NO3 per mg NO3-N


@dataclass(frozen=True)
class DrinkingWaterLimits:
    name: str
    ph_min: float
    ph_max: float
    hardness_caco3: float
    tds: float
    sulfate: float
    iron: float
    manganese: float
    nitrate_n: float
    fluoride: float
    free_chlorine_min: float
    free_chlorine_max: float

    @property
    def nitrate_no3(self) -> float:
        return self.nitrate_n * NITRATE_N_TO_NO3


NOM_127_SSA1_2021 = DrinkingWaterLimits(
    name="NOM-127-SSA1-2021",
    ph_min=6.5,
    ph_max=8.5,
    hardness_caco3=500.0,
    tds=1000.0,
    sulfate=400.0,
    iron=0.30,
    manganese=0.15,
    nitrate_n=11.0,
    fluoride=1.0,
    free_chlorine_min=0.2,
    free_chlorine_max=1.5,
)
