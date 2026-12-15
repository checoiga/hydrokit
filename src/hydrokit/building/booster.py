"""Constant-pressure booster with a variable frequency drive (VFD) for a dwelling.

The drive changes the pump speed to hold a pressure set point at the pump
discharge, whatever the flow. Sizing:

    set point = pressure needed at the most demanding fixture
              + elevation from the pump to that fixture
              + friction in the pipe to it at peak flow
              + losses in meter, filters, softener (fixed allowance)

    pump head = set point − suction head (water level above the pump inlet)

The pump must deliver the peak flow at that head at full speed (or below, to
keep a margin). With the affinity laws (Q ∝ n, H ∝ n²) the drive speed needed
at any flow follows; at very low flow the drive "sleeps" and a small pressure
tank covers leaks and single taps.

Typical values used as defaults (check the fixture makers' data and the drive
manual): 1.4 bar (20 psi) at a shower with a pressure-balancing or
thermostatic valve; pipe velocity up to 2 m/s; a few-litre precharged tank at
about 70 % of the set point.
"""

from __future__ import annotations

import math
import tomllib
from dataclasses import dataclass, field
from pathlib import Path

from hydrokit.building.fixtures import Dwelling
from hydrokit.hydraulics import power, pumps
from hydrokit.hydraulics.pipes import Pipe
from hydrokit.units import G, LPM_PER_GPM, WATER_DENSITY

BAR_PER_M = WATER_DENSITY * G / 1e5
NOMINAL_PVC_ID_MM = {  # common internal diameters (approximate), mm
    '1/2"': 15.8, '3/4"': 20.9, '1"': 26.6, '1 1/4"': 35.1, '1 1/2"': 40.9, '2"': 52.5, '2 1/2"': 62.7, '3"': 77.9,
}


@dataclass
class Building:
    highest_fixture_m: float  # above the pump
    pipe_length_m: float  # to the most demanding fixture
    min_fixture_pressure_bar: float = 1.4
    suction_head_m: float = 0.0  # water level above the pump inlet (negative = lift)
    equipment_loss_bar: float = 0.3  # meter, filters, softener, check valves
    fittings_allowance: float = 0.3  # extra pipe length fraction for fittings
    max_velocity_m_s: float = 2.0
    people: int = 4
    litres_per_person_day: float = 200.0
    storage_days: float = 1.0


@dataclass
class BoosterDesign:
    peak_lpm: float
    pipe_size: str
    pipe_velocity_m_s: float
    friction_bar: float
    set_point_bar: float
    pump_head_m: float
    hydraulic_kw: float
    motor_hp: float
    tank_precharge_bar: float
    cistern_l: float
    pump_speed_at_peak: float | None = None
    pump_speed_one_fixture: float | None = None
    warnings: list[str] = field(default_factory=list)


def pick_pipe(flow_lpm: float, max_velocity_m_s: float) -> tuple[str, float]:
    """Smallest nominal pipe whose velocity stays below the limit."""
    for name, d in NOMINAL_PVC_ID_MM.items():
        v = flow_lpm / 60000.0 / (math.pi * (d / 1000) ** 2 / 4)
        if v <= max_velocity_m_s:
            return name, d
    raise ValueError("Flow too large for the pipe table")


def speed_for_duty(curve: pumps.PumpCurve, flow_lpm: float, head_bar: float) -> float | None:
    """Speed ratio n at which the pump delivers flow_lpm at head_bar:
    n² · H₁(Q/n) = H. None if even full speed is not enough."""
    def head_at(n: float) -> float:
        q1 = flow_lpm / n
        if q1 > curve.max_flow:
            return -1.0
        return n * n * curve.pressure(q1)

    if head_at(1.0) < head_bar:
        return None
    lo, hi = 0.05, 1.0
    for _ in range(60):
        mid = (lo + hi) / 2
        if head_at(mid) >= head_bar:
            hi = mid
        else:
            lo = mid
    return hi


def design(
    home: Dwelling,
    bldg: Building,
    curve: pumps.PumpCurve | None = None,
    pump_efficiency: float = 0.55,
) -> BoosterDesign:
    q = home.peak_lpm
    warnings: list[str] = []
    size, d = pick_pipe(q, bldg.max_velocity_m_s)
    pipe = Pipe(bldg.pipe_length_m * (1 + bldg.fittings_allowance), d, "pvc", method="hazen-williams")
    friction = pipe.loss_bar(q)
    set_point = (
        bldg.min_fixture_pressure_bar
        + bldg.highest_fixture_m * BAR_PER_M
        + friction
        + bldg.equipment_loss_bar
    )
    head_m = set_point / BAR_PER_M - bldg.suction_head_m
    hyd = WATER_DENSITY * G * q / 60000.0 * head_m / 1000.0
    shaft = hyd / pump_efficiency
    motor = power.select_motor_hp(shaft, 1.0)
    if set_point > 4.5:
        warnings.append(
            f"Set point {set_point:.1f} bar is high for a home: consider pressure-reducing valves on lower floors."
        )

    n_peak = n_one = None
    if curve is not None:
        head_bar = head_m * BAR_PER_M
        n_peak = speed_for_duty(curve, q, head_bar)
        n_one = speed_for_duty(curve, 3.0 * LPM_PER_GPM, head_bar)  # one fixture ≈ 3 gpm
        if n_peak is None:
            warnings.append("The pump cannot reach the peak flow at the set point even at full speed.")
        elif n_peak > 0.95:
            warnings.append(f"The pump needs {n_peak:.0%} speed at peak: little margin, consider the next size.")
        if n_one is not None and n_one < 0.5:
            warnings.append(
                f"A single fixture needs only {n_one:.0%} speed: check the drive's minimum frequency and sleep mode."
            )

    cistern = bldg.people * bldg.litres_per_person_day * bldg.storage_days
    return BoosterDesign(
        peak_lpm=q,
        pipe_size=size,
        pipe_velocity_m_s=pipe.velocity(q),
        friction_bar=friction,
        set_point_bar=set_point,
        pump_head_m=head_m,
        hydraulic_kw=hyd,
        motor_hp=motor,
        tank_precharge_bar=0.7 * set_point,
        cistern_l=cistern,
        pump_speed_at_peak=n_peak,
        pump_speed_one_fixture=n_one,
        warnings=warnings,
    )


# ---- file input and report ----------------------------------------------------


def load(path: str | Path) -> tuple[str, Dwelling, Building, pumps.PumpCurve | None, float]:
    with open(path, "rb") as fh:
        return from_dict(tomllib.load(fh))


def from_dict(cfg: dict) -> tuple[str, Dwelling, Building, pumps.PumpCurve | None, float]:
    home = Dwelling(**cfg.get("fixtures", {}), **cfg.get("continuous", {}))
    bldg = Building(**cfg["building"])
    curve = None
    eff = 0.55
    if "pump" in cfg:
        p = cfg["pump"]
        curve = pumps.PumpCurve.from_head(p.get("name", "pump"), [tuple(x) for x in p["points_lpm_m"]])
        eff = float(p.get("efficiency", eff))
    return cfg.get("name", "dwelling"), home, bldg, curve, eff


def render(name: str, home: Dwelling, bldg: Building, curve: pumps.PumpCurve | None, eff: float) -> str:
    d = design(home, bldg, curve, eff)
    lines = [f"# Constant-pressure system — {name}", "", "## Demand (Hunter's method)", "",
             "| Fixtures | wsfu |", "|---|---|"]
    for k, v in home.wsfu_breakdown().items():
        lines.append(f"| {k} | {v:.1f} |")
    lines += [
        f"| **total** | **{home.wsfu:.1f}** |",
        "",
        f"- Intermittent peak: {home.intermittent_lpm:.0f} L/min ({home.intermittent_lpm / LPM_PER_GPM:.1f} gpm)",
    ]
    if home.continuous_lpm:
        lines.append(f"- Continuous demand added (hose bibbs, irrigation, other): {home.continuous_lpm:.0f} L/min")
    lines += [
        f"- **Design flow: {d.peak_lpm:.0f} L/min ({d.peak_lpm * 0.06:.2f} m³/h)**",
        "",
        "## Pressure",
        f"- {bldg.min_fixture_pressure_bar:g} bar at the most demanding fixture",
        f"- + {bldg.highest_fixture_m:g} m elevation = {bldg.highest_fixture_m * BAR_PER_M:.2f} bar",
        f"- + friction in {bldg.pipe_length_m:g} m of {d.pipe_size} pipe (+{bldg.fittings_allowance:.0%} fittings) "
        f"= {d.friction_bar:.2f} bar at {d.pipe_velocity_m_s:.1f} m/s",
        f"- + equipment allowance = {bldg.equipment_loss_bar:g} bar",
        f"- **Set point: {d.set_point_bar:.2f} bar ({d.set_point_bar * 14.5038:.0f} psi)**",
        "",
        "## Pump and drive",
        f"- Duty point: {d.peak_lpm:.0f} L/min at {d.pump_head_m:.1f} m"
        + (f" (suction head {bldg.suction_head_m:+g} m)" if bldg.suction_head_m else ""),
        f"- Hydraulic power {d.hydraulic_kw:.2f} kW; at {eff:.0%} pump efficiency → motor ≥ {d.motor_hp:g} HP",
        f"- Pressure tank precharge ≈ {d.tank_precharge_bar:.1f} bar (70 % of set point; follow the drive manual)",
    ]
    if curve is not None:
        lines.append(f"- Pump: {curve.name}")
        if d.pump_speed_at_peak is not None:
            lines.append(f"  - speed at peak flow: {d.pump_speed_at_peak:.0%} ({d.pump_speed_at_peak * 60:.0f} Hz at 60 Hz)")
        if d.pump_speed_one_fixture is not None:
            lines.append(f"  - speed for one fixture: {d.pump_speed_one_fixture:.0%} ({d.pump_speed_one_fixture * 60:.0f} Hz)")
    lines += [
        "",
        "## Storage",
        f"- Cistern ≥ {d.cistern_l:,.0f} L ({bldg.people} people × {bldg.litres_per_person_day:g} L/day × "
        f"{bldg.storage_days:g} day)",
    ]
    if d.warnings:
        lines += ["", "## Warnings"] + [f"- {w}" for w in d.warnings]
    return "\n".join(lines)
