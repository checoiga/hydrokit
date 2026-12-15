"""Well pumping: total dynamic head, system curve, pump choice and energy.

    well ──(column pipe)──> wellhead ──(line pipes)──> tank inlet or irrigation laterals

Total dynamic head (TDH), in metres:

    TDH = pumping level below the wellhead           (static level + drawdown)
        + elevation of the discharge above the wellhead
        + friction in the column and line pipes
        + pressure required at the discharge          (0 for a free tank inlet)

Drawdown is taken from the well's specific capacity (flow per metre of
drawdown, from a pumping test) and grows linearly with the flow, which is
reasonable for the confined, well-developed wells a test describes; use the
test's own curve when there is one.

Submersible checks:
* the pump intake must stay below the pumping level with some submergence
  (default 3 m);
* water must flow past the motor fast enough to cool it. Many makers ask for
  about 0.08 m/s (0.25 ft/s) for 4" motors and more for larger ones; the
  default here is 0.08 m/s; follow the motor's data sheet.
"""

from __future__ import annotations

import math
import tomllib
from dataclasses import dataclass, field
from pathlib import Path

from hydrokit.hydraulics import power, pumps
from hydrokit.hydraulics.pipes import Pipe
from hydrokit.pumping.irrigation import BAR_PER_M, Sprinkler, lateral
from hydrokit.units import G, WATER_DENSITY

M_PER_BAR = 1.0 / BAR_PER_M


@dataclass
class Well:
    static_level_m: float  # below the wellhead
    specific_capacity_lps_per_m: float  # flow per metre of drawdown
    pump_setting_m: float  # pump intake depth below the wellhead
    casing_diameter_mm: float = 152.4  # 6"
    motor_diameter_mm: float = 101.6  # 4"
    min_submergence_m: float = 3.0
    min_cooling_velocity_m_s: float = 0.08

    def drawdown_m(self, flow_lpm: float) -> float:
        return flow_lpm / 60.0 / self.specific_capacity_lps_per_m

    def pumping_level_m(self, flow_lpm: float) -> float:
        return self.static_level_m + self.drawdown_m(flow_lpm)

    def cooling_velocity_m_s(self, flow_lpm: float) -> float:
        annulus = math.pi / 4 * ((self.casing_diameter_mm / 1000) ** 2 - (self.motor_diameter_mm / 1000) ** 2)
        return flow_lpm / 60000.0 / annulus


@dataclass
class Discharge:
    """Where the water goes."""

    kind: str  # "tank" or "irrigation"
    elevation_m: float  # above the wellhead (tank inlet or lateral inlet)
    pressure_bar: float = 0.0  # extra pressure at the inlet (tank: 0)
    sprinkler: Sprinkler | None = None
    sprinklers_per_lateral: int = 0
    laterals_running: int = 0
    spacing_m: float = 12.0
    lateral_diameter_mm: float = 50.0
    lateral_slope_m: float = 0.0

    def required_pressure_bar(self, flow_lpm: float) -> float:
        if self.kind == "tank":
            return self.pressure_bar
        # Sprinklers behave as orifices (Q ∝ √P) and lateral friction also grows
        # about as Q², so the whole inlet pressure scales with (Q / Q_design)².
        lat = self.lateral()
        q_design = self.design_flow_lpm()
        scale = (flow_lpm / q_design) ** 2 if q_design else 1.0
        return (lat.inlet_pressure_bar + self.pressure_bar) * scale

    def lateral(self):
        if self.sprinkler is None:
            raise ValueError("Irrigation discharge needs a sprinkler")
        return lateral(
            self.sprinkler, self.sprinklers_per_lateral, self.spacing_m,
            self.lateral_diameter_mm, elevation_change_m=self.lateral_slope_m,
        )

    def design_flow_lpm(self) -> float | None:
        if self.kind == "irrigation" and self.sprinkler is not None:
            return self.sprinkler.flow_lpm * self.sprinklers_per_lateral * self.laterals_running
        return None


@dataclass
class WellSystem:
    name: str
    well: Well
    column: Pipe
    line: list[Pipe]
    discharge: Discharge
    design_flow_lpm: float
    hours_per_day: float = 12.0
    energy_cost_per_kwh: float | None = None
    pump_candidates: list[tuple[pumps.PumpCurve, float, float]] = field(default_factory=list)
    # (curve, pump efficiency at the duty point, motor nameplate HP)
    motor_efficiency: float = 0.82  # submersible motors are typically 0.75–0.85
    service_factor: float = 1.15

    def tdh_m(self, flow_lpm: float) -> float:
        friction = self.column.loss_m(flow_lpm) + sum(p.loss_m(flow_lpm) for p in self.line)
        return (
            self.well.pumping_level_m(flow_lpm)
            + self.discharge.elevation_m
            + friction
            + self.discharge.required_pressure_bar(flow_lpm) * M_PER_BAR
        )

    def breakdown_m(self, flow_lpm: float) -> dict[str, float]:
        return {
            "static level": self.well.static_level_m,
            "drawdown": self.well.drawdown_m(flow_lpm),
            "elevation to discharge": self.discharge.elevation_m,
            "column friction": self.column.loss_m(flow_lpm),
            "line friction": sum(p.loss_m(flow_lpm) for p in self.line),
            "pressure at discharge": self.discharge.required_pressure_bar(flow_lpm) * M_PER_BAR,
        }


@dataclass
class PumpCheck:
    name: str
    flow_lpm: float
    tdh_m: float
    motor_hp: float
    shaft_kw: float
    input_kw: float
    meets_flow: bool
    warnings: list[str]

    @property
    def acceptable(self) -> bool:
        return self.meets_flow and not self.warnings


def hydraulic_kw(flow_lpm: float, head_m: float) -> float:
    return WATER_DENSITY * G * flow_lpm / 60000.0 * head_m / 1000.0


def operating_point(system: WellSystem, curve: pumps.PumpCurve) -> tuple[float, float]:
    """(flow L/min, head m) where the pump curve meets the system curve."""
    def balance(q: float) -> float:
        return curve.pressure(q) * M_PER_BAR - system.tdh_m(q)

    if balance(0.0) <= 0:
        return 0.0, curve.pressure(0.0) * M_PER_BAR
    q = pumps._bisect(balance, 0.0, curve.max_flow)
    return q, curve.pressure(q) * M_PER_BAR


def check_pump(system: WellSystem, curve: pumps.PumpCurve, efficiency: float, motor_hp: float) -> PumpCheck:
    q, h = operating_point(system, curve)
    warns: list[str] = []
    w = system.well
    if q > 0:
        submergence = w.pump_setting_m - w.pumping_level_m(q)
        if submergence < w.min_submergence_m:
            warns.append(f"Only {submergence:.1f} m of submergence (want ≥ {w.min_submergence_m:.0f} m): lower the pump.")
        v = w.cooling_velocity_m_s(q)
        if v < w.min_cooling_velocity_m_s:
            warns.append(f"Cooling velocity past the motor {v:.3f} m/s below {w.min_cooling_velocity_m_s} m/s: use a flow sleeve.")
    else:
        warns.append("The pump cannot reach the discharge: no flow.")
    shaft_kw = hydraulic_kw(q, h) / efficiency if q > 0 else 0.0
    input_kw = shaft_kw / system.motor_efficiency
    limit_kw = motor_hp * 0.7457 * system.service_factor
    if shaft_kw > limit_kw:
        warns.append(
            f"Needs {shaft_kw / 0.7457:.1f} HP at the shaft: above the {motor_hp:g} HP motor "
            f"with service factor {system.service_factor:g}."
        )
    return PumpCheck(curve.name, q, h, motor_hp, shaft_kw, input_kw, q >= 0.98 * system.design_flow_lpm, warns)


def recommend(system: WellSystem) -> PumpCheck | None:
    """Smallest-motor candidate that meets the flow with no warnings."""
    checks = [check_pump(system, c, e, hp) for c, e, hp in system.pump_candidates]
    good = [c for c in checks if c.acceptable]
    return min(good, key=lambda c: (c.motor_hp, c.input_kw)) if good else None


# ---- loading and report ---------------------------------------------------------


def _pipe(d: dict) -> Pipe:
    return Pipe(
        length_m=float(d["length_m"]), diameter_mm=float(d["diameter_mm"]),
        material=d.get("material", "pvc"), fittings_k=float(d.get("fittings_k", 0.0)),
        method=d.get("method", "hazen-williams"), hw_c=d.get("hw_c"),
    )


def load(path: str | Path) -> WellSystem:
    with open(path, "rb") as fh:
        return from_dict(tomllib.load(fh))


def from_dict(cfg: dict) -> WellSystem:
    well = Well(**cfg["well"])
    dis = dict(cfg["discharge"])
    spr = dis.pop("sprinkler", None)
    discharge = Discharge(**dis, sprinkler=Sprinkler(**spr) if spr else None)
    flow = cfg["design"].get("flow_lpm")
    if flow is None and "flow_lps" in cfg["design"]:
        flow = cfg["design"]["flow_lps"] * 60.0
    if flow is None and "flow_m3h" in cfg["design"]:
        flow = cfg["design"]["flow_m3h"] * 1000.0 / 60.0
    if flow is None:
        flow = discharge.design_flow_lpm()
    if flow is None:
        raise ValueError("Give design.flow_lpm, flow_lps or flow_m3h (or an irrigation discharge)")
    cands = []
    for p in cfg.get("pumps", []):
        curve = pumps.PumpCurve.from_head(p["name"], [tuple(x) for x in p["points_lpm_m"]])
        cands.append((curve, float(p.get("efficiency", 0.55)), float(p["motor_hp"])))
    return WellSystem(
        name=cfg.get("name", "well"),
        well=well,
        column=_pipe(cfg["column"]),
        line=[_pipe(x) for x in cfg.get("line", [])],
        discharge=discharge,
        design_flow_lpm=float(flow),
        hours_per_day=float(cfg["design"].get("hours_per_day", 12.0)),
        energy_cost_per_kwh=cfg["design"].get("energy_cost_per_kwh"),
        pump_candidates=cands,
    )


def render(s: WellSystem) -> str:
    q = s.design_flow_lpm
    tdh = s.tdh_m(q)
    lines = [
        f"# Well pumping — {s.name}",
        "",
        f"## Duty point: {q:.0f} L/min ({q / 60:.2f} L/s, {q * 0.06:.1f} m³/h) at {tdh:.1f} m TDH",
        "",
        "| Component | m |",
        "|---|---|",
    ]
    for k, v in s.breakdown_m(q).items():
        lines.append(f"| {k} | {v:.1f} |")
    lines.append(f"| **total dynamic head** | **{tdh:.1f}** |")
    hyd = hydraulic_kw(q, tdh)
    shaft = hyd / 0.70
    lines += [
        "",
        f"Hydraulic power {hyd:.2f} kW; with a 70 % efficient pump the shaft needs {shaft:.2f} kW "
        f"→ motor ≥ {power.select_motor_hp(shaft, 1.0):g} HP. Ask suppliers for a pump at this duty point.",
    ]
    if s.discharge.kind == "irrigation":
        lat = s.discharge.lateral()
        lines += [
            "",
            "## Irrigation",
            f"- {s.discharge.laterals_running} laterals × {s.discharge.sprinklers_per_lateral} sprinklers "
            f"({s.discharge.sprinkler.name}, {s.discharge.sprinkler.flow_lpm:g} L/min at "
            f"{s.discharge.sprinkler.pressure_bar:g} bar), {s.discharge.lateral_diameter_mm:g} mm laterals",
            f"- lateral friction {lat.friction_m:.1f} m, inlet pressure {lat.inlet_pressure_bar:.2f} bar, "
            f"pressure variation {lat.pressure_variation:.0%} "
            + ("(ok, ≤ 20 %)" if lat.ok else "(**above 20 %: larger lateral or shorter run**)"),
        ]
    for p in s.line + [s.column]:
        v = p.velocity(q)
        if v > 2.0:
            lines.append(f"- ⚠ {p.diameter_mm:g} mm pipe runs at {v:.1f} m/s: consider the next size (≤ 1.5–2 m/s).")
    if s.pump_candidates:
        lines += ["", "## Pump candidates", "",
                  "| Pump | Flow L/min | Head m | Motor | Input kW | Meets flow | Notes |", "|---|---|---|---|---|---|---|"]
        for curve, eff, hp in s.pump_candidates:
            c = check_pump(s, curve, eff, hp)
            lines.append(
                f"| {c.name} | {c.flow_lpm:.0f} | {c.tdh_m:.1f} | {c.motor_hp:g} HP | {c.input_kw:.2f} | "
                f"{'yes' if c.meets_flow else 'no'} | {'; '.join(c.warnings) or 'ok'} |"
            )
        best = recommend(s)
        lines.append("")
        lines.append(
            f"**Recommended:** {best.name} — {best.flow_lpm:.0f} L/min at {best.tdh_m:.1f} m, "
            f"{best.input_kw:.2f} kW from the line."
            if best
            else "**No candidate** meets the flow without warnings: look for another pump."
        )
        if s.energy_cost_per_kwh:
            lines.append("")
            for curve, eff, hp in s.pump_candidates:
                c = check_pump(s, curve, eff, hp)
                if c.flow_lpm > 0:
                    kwh_m3 = c.input_kw / (c.flow_lpm * 0.06)
                    lines.append(
                        f"- {c.name}: {kwh_m3:.3f} kWh/m³, {c.input_kw * s.hours_per_day:.1f} kWh/day, "
                        f"≈ {c.input_kw * s.hours_per_day * 30 * s.energy_cost_per_kwh:,.0f} per month"
                    )
    return "\n".join(lines)
