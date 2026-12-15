"""Impact pressure versus distance.

The jet force F = ρ·Q·v (see nozzles.impact_force) is spread over an area
that grows with distance. Two pressures describe the result:

* peak impact pressure   F / area struck at one instant. This decides whether
                         a bonded grease film is broken.
* mean impact pressure   F / footprint swept by the spray. For a fan both are
                         the same; for a rotary nozzle the jet hits a small
                         spot at a time while sweeping a much larger circle.

Model:

1. The jet spreads geometrically: a fan sheet grows in width and thickness, a
   "0°" solid stream opens in a narrow cone (3° by default).
2. The jet loses force in air (drag on the drops after it breaks up, air
   entrainment): F(x) = F0 · exp(−x / λ). λ is the attenuation length, 3 m by
   default. It can be calibrated from two field tests at different distances
   with `calibrate_attenuation`.

Field reference (hypothetical-free summary of a user test): a 1600 psi,
14 L/min washer with a red 0° tip cleaned thick grease after a degreaser soak
at 2.5 m and left spots at 3 m. The model's value for that lance at 2.5 m is
the impact the automatic design has to reach.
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


ATTENUATION_M = 3.0  # force lost in air: F(x) = F0·exp(−x/λ); 0 or None = no loss


def air_factor(distance_m: float, attenuation_m: float | None = None) -> float:
    lam = ATTENUATION_M if attenuation_m is None else attenuation_m
    return math.exp(-distance_m / lam) if lam and lam > 0 else 1.0


class attenuation:
    """Use another attenuation length inside a `with` block."""

    def __init__(self, length_m: float | None):
        self.length_m = length_m

    def __enter__(self):
        global ATTENUATION_M
        self._old, ATTENUATION_M = ATTENUATION_M, self.length_m
        return self

    def __exit__(self, *exc):
        global ATTENUATION_M
        ATTENUATION_M = self._old
        return False


def peak_impact_bar(nozzle: Nozzle, pressure_bar: float, distance_m: float,
                    attenuation_m: float | None = None) -> float:
    force = impact_force(nozzle.flow(pressure_bar), pressure_bar) * air_factor(distance_m, attenuation_m)
    return force / struck_area_m2(nozzle, pressure_bar, distance_m) / PA_PER_BAR


def mean_impact_bar(nozzle: Nozzle, pressure_bar: float, distance_m: float,
                    attenuation_m: float | None = None) -> float:
    force = impact_force(nozzle.flow(pressure_bar), pressure_bar) * air_factor(distance_m, attenuation_m)
    return force / footprint_area_m2(nozzle, pressure_bar, distance_m) / PA_PER_BAR


def calibrate_attenuation(test_a: tuple[Nozzle, float, float], test_b: tuple[Nozzle, float, float],
                          lo: float = 0.2, hi: float = 50.0) -> float | None:
    """Attenuation length that makes two field tests agree.

    Each test is (nozzle, pressure bar, largest distance at which it still
    cleaned). Both mark the same cleaning threshold, so λ is the value where
    their peak impacts are equal. Returns None if no λ in [lo, hi] does it
    (then the tests disagree for another reason: check flows and distances)."""
    def diff(lam: float) -> float:
        a = peak_impact_bar(test_a[0], test_a[1], test_a[2], lam)
        b = peak_impact_bar(test_b[0], test_b[1], test_b[2], lam)
        return math.log(a / b)

    f_lo, f_hi = diff(lo), diff(hi)
    if f_lo * f_hi > 0:
        return None
    for _ in range(80):
        mid = math.sqrt(lo * hi)
        f_mid = diff(mid)
        if f_lo * f_mid <= 0:
            hi, f_hi = mid, f_mid
        else:
            lo, f_lo = mid, f_mid
    return math.sqrt(lo * hi)


def impact_profile(
    nozzle: Nozzle, pressure_bar: float, distances_m: list[float]
) -> list[tuple[float, float, float]]:
    """(distance, peak bar, mean bar) for each distance."""
    return [
        (d, peak_impact_bar(nozzle, pressure_bar, d), mean_impact_bar(nozzle, pressure_bar, d))
        for d in distances_m
    ]
