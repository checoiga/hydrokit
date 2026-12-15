"""Discharge limits to municipal sewers.

NOM-002-SEMARNAT-1996 (Mexico, DOF 3 June 1998), Table 1 and sections 4.3–4.4.
Values in mg/L except settleable solids (mL/L). BOD5 and total suspended
solids are not fixed by this standard: they come from the local authority's
discharge conditions, so they are inputs here. Check the official text and
any local regulation, which may be stricter.
"""

from __future__ import annotations

from dataclasses import dataclass


@dataclass(frozen=True)
class Limit:
    monthly: float
    daily: float
    instant: float


NOM_002_SEMARNAT_1996 = {
    "fats_oils": Limit(50, 75, 100),
    "settleable_solids_ml_l": Limit(5, 7.5, 10),
    "As": Limit(0.5, 0.75, 1),
    "Cd": Limit(0.5, 0.75, 1),
    "CN": Limit(1, 1.5, 2),
    "Cu": Limit(10, 15, 20),
    "Cr6": Limit(0.5, 0.75, 1),
    "Hg": Limit(0.01, 0.015, 0.02),
    "Ni": Limit(4, 6, 8),
    "Pb": Limit(1, 1.5, 2),
    "Zn": Limit(6, 9, 12),
}

PH_MIN, PH_MAX = 5.5, 10.0
TEMPERATURE_MAX_C = 40.0
NAME = "NOM-002-SEMARNAT-1996"
