"""Impact pressure versus distance.

The jet force F = ρ·Q·v (see nozzles.impact_force) is spread over an area
that grows with distance. Two pressures describe the result:

* peak impact pressure   F / area struck at one instant. This decides whether
                         a bonded grease film is broken.
* mean impact pressure   F / footprint swept by the spray. For a fan both are
                         the same; for a rotary nozzle the jet hits a small
                         spot at a time while sweeping a much larger circle.

Model: momentum is conserved and the jet only spreads geometrically. Air drag
and jet break-up reduce impact further at long distances, so values beyond
about 40–50 cm are optimistic. Use them to compare options at the same
distances and confirm with a test.
"""

from __future__ import annotations

import math

from hydrokit.spray.nozzles import Nozzle, impact_force, jet_velocity
from hydrokit.units import PA_PER_BAR, lpm_to_m3s


def exit_area_m2(nozzle: Nozzle, pressure_bar: float) -> float:
    """Effective jet area at the orifice, Q / v."""
    return lpm_to_m3s(nozzle.flow(pressure_bar)) / jet_velocity(pressure_bar)


def struck_area_m2(nozzle: Nozzle, pressure_bar: float, distance_m: float) -> float:
    """Area hit at one instant at a given path length from the nozzle."""
    a0 = exit_area_m2(nozzle, pressure_bar)
    if nozzle.pattern == "flat_fan":
        width = 2.0 * distance_m * math.tan(math.radians(nozzle.spray_angle_deg) / 2.0)
        thick = 2.0 * distance_m * math.tan(math.radians(nozzle.thickness_angle_deg) / 2.0)
        return max(a0, width * thick)
    if nozzle.pattern == "full_cone":
        r = distance_m * math.tan(math.radians(nozzle.spray_angle_deg) / 2.0)
        return max(a0, math.pi * r * r)
    # solid_stream and rotary: a round jet that diverges slowly
    d0 = math.sqrt(4.0 * a0 / math.pi)
    d = d0 + 2.0 * distance_m * math.tan(math.radians(nozzle.jet_half_angle_deg))
    return math.pi * d * d / 4.0


def footprint_area_m2(nozzle: Nozzle, pressure_bar: float, distance_m: float) -> float:
    """Area covered by the spray over time (one rotation for a rotary nozzle)."""
    if nozzle.pattern == "rotary":
        r = distance_m * math.tan(math.radians(nozzle.spray_angle_deg) / 2.0)
        jet = struck_area_m2(nozzle, pressure_bar, distance_m)
        return max(math.pi * r * r, jet)
    return struck_area_m2(nozzle, pressure_bar, distance_m)


def peak_impact_bar(nozzle: Nozzle, pressure_bar: float, distance_m: float) -> float:
    force = impact_force(nozzle.flow(pressure_bar), pressure_bar)
    return force / struck_area_m2(nozzle, pressure_bar, distance_m) / PA_PER_BAR


def mean_impact_bar(nozzle: Nozzle, pressure_bar: float, distance_m: float) -> float:
    force = impact_force(nozzle.flow(pressure_bar), pressure_bar)
    return force / footprint_area_m2(nozzle, pressure_bar, distance_m) / PA_PER_BAR


def impact_profile(
    nozzle: Nozzle, pressure_bar: float, distances_m: list[float]
) -> list[tuple[float, float, float]]:
    """(distance, peak bar, mean bar) for each distance."""
    return [
        (d, peak_impact_bar(nozzle, pressure_bar, d), mean_impact_bar(nozzle, pressure_bar, d))
        for d in distances_m
    ]
