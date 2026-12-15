"""Peak water demand of a dwelling from its fixtures (Hunter's method).

Each fixture gets a weight in water supply fixture units (wsfu) reflecting how
much water it uses, how long and how often. The total load converts to a
probable peak flow through Hunter's curve. Continuous demands (hose bibbs,
irrigation, cooling) are not fixture units: their flow is added on top.

Source of the values: International Plumbing Code, Appendix E,
Table E103.3(2) (private occupancy, total load) and Table E103.3(3)
(systems predominantly for flush tanks), as published in the 2022 New York
City Plumbing Code. Local codes may use other tables (e.g. "unidades mueble"
in Mexican municipal regulations); pass your own if required.
"""

from __future__ import annotations

from dataclasses import dataclass, field

from hydrokit.units import LPM_PER_GPM

# Private occupancy, total (cold + hot) load in wsfu.
WSFU_PRIVATE = {
    "bathroom_group": 3.6,  # water closet (flush tank) + lavatory + shower or tub
    "water_closet": 2.2,  # flush tank
    "lavatory": 0.7,
    "shower": 1.4,
    "bathtub": 1.4,
    "kitchen_sink": 1.4,
    "dishwasher": 1.4,
    "clothes_washer": 1.4,
    "laundry_sink": 1.4,
}

# Table E103.3(3), flush-tank systems: (wsfu, gpm).
HUNTER_FLUSH_TANK_GPM = [
    (1, 3.0), (2, 5.0), (3, 6.5), (4, 8.0), (5, 9.4), (6, 10.7), (7, 11.8), (8, 12.8),
    (9, 13.7), (10, 14.6), (11, 15.4), (12, 16.0), (13, 16.5), (14, 17.0), (15, 17.5),
    (16, 18.0), (17, 18.4), (18, 18.8), (19, 19.2), (20, 19.6), (25, 21.5), (30, 23.3),
    (35, 24.9), (40, 26.3), (45, 27.7), (50, 29.1), (60, 32.0), (70, 35.0), (80, 38.0),
    (90, 41.0), (100, 43.5), (120, 48.0), (140, 52.5), (160, 57.0), (180, 61.0), (200, 65.0),
]

HOSE_BIBB_GPM = 5.0  # continuous demand per hose bibb in use


def hunter_gpm(wsfu: float) -> float:
    """Probable peak demand in US gal/min for a load in wsfu (linear interpolation)."""
    if wsfu <= 0:
        return 0.0
    table = HUNTER_FLUSH_TANK_GPM
    if wsfu > table[-1][0]:
        raise ValueError("Above 200 wsfu: use the full code table for larger buildings")
    if wsfu <= table[0][0]:
        return table[0][1] * wsfu  # below one fixture unit, proportional
    for (x0, y0), (x1, y1) in zip(table, table[1:]):
        if x0 <= wsfu <= x1:
            return y0 + (y1 - y0) * (wsfu - x0) / (x1 - x0)
    raise AssertionError("unreachable")


def hunter_lpm(wsfu: float) -> float:
    return hunter_gpm(wsfu) * LPM_PER_GPM


@dataclass
class Dwelling:
    """Fixture counts of a dwelling.

    full_bathrooms: water closet + lavatory + shower (a "bathroom group").
    half_bathrooms: water closet + lavatory.
    Extra lavatories, showers or tubs outside those groups go in their own fields.
    """

    full_bathrooms: int = 0
    half_bathrooms: int = 0
    extra_lavatories: int = 0
    extra_showers: int = 0
    bathtubs: int = 0
    kitchen_sinks: int = 1
    dishwashers: int = 0
    clothes_washers: int = 0
    laundry_sinks: int = 0
    hose_bibbs_in_use: int = 0  # running at the same time as the peak
    irrigation_lpm: float = 0.0  # continuous, only if it runs at peak times
    other_continuous_lpm: float = 0.0
    custom_wsfu: dict[str, float] = field(default_factory=dict)  # name → wsfu, e.g. a bidet

    def __post_init__(self) -> None:
        for name, value in vars(self).items():
            if isinstance(value, (int, float)) and value < 0:
                raise ValueError(f"{name} must not be negative")

    def wsfu_breakdown(self) -> dict[str, float]:
        w = WSFU_PRIVATE
        parts = {
            "full bathrooms": self.full_bathrooms * w["bathroom_group"],
            "half bathrooms": self.half_bathrooms * (w["water_closet"] + w["lavatory"]),
            "extra lavatories": self.extra_lavatories * w["lavatory"],
            "extra showers": self.extra_showers * w["shower"],
            "bathtubs": self.bathtubs * w["bathtub"],
            "kitchen sinks": self.kitchen_sinks * w["kitchen_sink"],
            "dishwashers": self.dishwashers * w["dishwasher"],
            "clothes washers": self.clothes_washers * w["clothes_washer"],
            "laundry sinks": self.laundry_sinks * w["laundry_sink"],
        }
        parts.update(self.custom_wsfu)
        return {k: v for k, v in parts.items() if v}

    @property
    def wsfu(self) -> float:
        return sum(self.wsfu_breakdown().values())

    @property
    def intermittent_lpm(self) -> float:
        return hunter_lpm(self.wsfu)

    @property
    def continuous_lpm(self) -> float:
        return self.hose_bibbs_in_use * HOSE_BIBB_GPM * LPM_PER_GPM + self.irrigation_lpm + self.other_continuous_lpm

    @property
    def peak_lpm(self) -> float:
        return self.intermittent_lpm + self.continuous_lpm
