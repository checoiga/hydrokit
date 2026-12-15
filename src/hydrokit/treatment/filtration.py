"""Pressure media filters (sand, multimedia, catalytic) and activated carbon.

Typical design values (adjust to the media supplier's data):

* multimedia / sand service rate 10–15 m/h, backwash 30–45 m/h
* catalytic iron/manganese media 8–12 m/h
* activated carbon: empty-bed contact time 2–5 min for dechlorination,
  10–20 min for organics and taste/odour
"""

from __future__ import annotations

import math
from dataclasses import dataclass

# Common fibreglass tank diameters, inches.
STANDARD_TANKS_IN = (8, 9, 10, 12, 13, 14, 16, 18, 21, 24, 30, 36, 42, 48, 54, 60, 63, 72)
M_PER_IN = 0.0254


@dataclass
class FilterDesign:
    required_area_m2: float
    tank_diameter_in: int
    tanks: int
    area_m2: float
    service_rate_m_h: float
    backwash_m3h: float
    bed_volume_l: float | None = None
    ebct_min: float | None = None


def _area(d_in: float) -> float:
    return math.pi * (d_in * M_PER_IN) ** 2 / 4.0


def _pick_tank(area_needed: float, max_tanks: int) -> tuple[int, int]:
    for tanks in range(1, max_tanks + 1):
        for d in STANDARD_TANKS_IN:
            if _area(d) * tanks >= area_needed:
                return d, tanks
    raise ValueError("Flow too large for the standard tank table; split into more units")


def media_filter(
    flow_m3h: float,
    service_rate_m_h: float = 12.0,
    backwash_rate_m_h: float = 35.0,
    max_tanks: int = 4,
) -> FilterDesign:
    """Size a pressure media filter: area = Q / service rate."""
    if flow_m3h <= 0 or service_rate_m_h <= 0:
        raise ValueError("Flow and service rate must be positive")
    need = flow_m3h / service_rate_m_h
    d, n = _pick_tank(need, max_tanks)
    area_one = _area(d)
    return FilterDesign(
        required_area_m2=need,
        tank_diameter_in=d,
        tanks=n,
        area_m2=area_one * n,
        service_rate_m_h=flow_m3h / (area_one * n),
        backwash_m3h=area_one * backwash_rate_m_h,  # tanks backwash one at a time
    )


def carbon_filter(
    flow_m3h: float,
    ebct_min: float = 4.0,
    service_rate_m_h: float = 12.0,
    backwash_rate_m_h: float = 25.0,
    bed_depth_m: float | None = None,
    max_tanks: int = 4,
) -> FilterDesign:
    """Size an activated-carbon filter from the empty-bed contact time.

    Bed volume = Q · EBCT. The tank is sized by the service rate; the bed depth
    then follows (or is checked, if given).
    """
    design = media_filter(flow_m3h, service_rate_m_h, backwash_rate_m_h, max_tanks)
    volume_m3 = flow_m3h * ebct_min / 60.0
    depth = volume_m3 / design.area_m2
    if bed_depth_m is not None and bed_depth_m > depth:
        volume_m3 = bed_depth_m * design.area_m2
    design.bed_volume_l = volume_m3 * 1000.0
    design.ebct_min = volume_m3 / flow_m3h * 60.0
    return design


def bed_depth_m(design: FilterDesign) -> float:
    if design.bed_volume_l is None:
        raise ValueError("Bed volume only exists for carbon designs")
    return design.bed_volume_l / 1000.0 / design.area_m2
