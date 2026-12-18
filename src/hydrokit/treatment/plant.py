"""Treatment that protects the installation and keeps the water safe in the pipes.

For each source (well water, dam water) the raw quality decides the steps:

| Step | Trigger | What it protects |
|---|---|---|
| Sand separator | sand > 5 mg/L | pump impellers, meters, valve seats |
| Coagulation, settling, filtration | turbidity > 5 NTU | everything downstream; makes disinfection work |
| Iron/manganese removal | Fe > 0.3 or Mn > 0.1 mg/L | deposits in mains, coloured water, meters |
| Scale control | Langelier index > +0.3 at the warmest network temperature | pumps, valves, small pipes |
| Corrosion control | Langelier index < −0.5 | metal mains, fittings, service lines |
| Chlorination | always | residual all the way to the far end |

Thresholds are made-up design triggers, all editable in ``Triggers``.

Where wells and dam water meet, they mix in proportion to what each source
delivered in the simulation; the blend gets its own Langelier index, because
two stable waters can make an unstable one.
"""

from __future__ import annotations

import math
from dataclasses import dataclass, field

from hydrokit.treatment.analysis import WaterAnalysis
from hydrokit.treatment.scaling import describe_lsi, langelier_or_none


@dataclass
class SourceWater:
    analysis: WaterAnalysis
    turbidity_ntu: float = 0.5
    sand_mg_l: float = 0.0
    chlorine_demand_mg_l: float = 0.8   # consumed before any residual appears


@dataclass
class Triggers:
    sand_mg_l: float = 5.0
    turbidity_ntu: float = 5.0
    iron_mg_l: float = 0.3
    manganese_mg_l: float = 0.1
    lsi_scale: float = 0.3
    lsi_corrosive: float = -0.5
    warm_network_c: float = 30.0
    residual_target_mg_l: float = 1.0     # leaving the plant or the well
    residual_min_mg_l: float = 0.2        # at the far end of the network
    chlorine_decay_per_day: float = 0.5   # first-order bulk decay
    filter_rate_m_h: float = 7.5
    settling_rate_m_h: float = 1.5
    iron_filter_rate_m_h: float = 10.0
    antiscalant_mg_l: float = 2.5


@dataclass
class Unit:
    step: str
    reason: str
    protects: str
    sizing: str


@dataclass
class TrainResult:
    source: str
    flow_lps: float
    units: list[Unit] = field(default_factory=list)
    lsi_cold: float = math.nan
    lsi_warm: float = math.nan
    chlorine_kg_day: float = 0.0


def _warm(w: WaterAnalysis, t: float) -> WaterAnalysis:
    return WaterAnalysis(w.name, w.ph, t, dict(w.ions), w.silica, w.tds_measured)


def train(src: SourceWater, flow_lps: float, trig: Triggers | None = None) -> TrainResult:
    """Treatment steps for a source delivering ``flow_lps`` (design flow)."""
    trig = trig or Triggers()
    w = src.analysis
    q_m3h = flow_lps * 3.6
    out = TrainResult(w.name, flow_lps)
    out.lsi_cold = langelier_or_none(w)
    out.lsi_warm = langelier_or_none(_warm(w, max(trig.warm_network_c, w.temperature_c)))
    if src.sand_mg_l > trig.sand_mg_l:
        units = math.ceil(flow_lps / 30.0)
        out.units.append(Unit("sand separator", f"sand {src.sand_mg_l:g} mg/L",
                              "pump impellers, meters, valve seats",
                              f"{units} hydrocyclone(s) of 30 L/s; {src.sand_mg_l * q_m3h * 24 / 1000:.1f} kg/day of sand"))
    if src.turbidity_ntu > trig.turbidity_ntu:
        out.units.append(Unit("coagulation, settling and filtration", f"turbidity {src.turbidity_ntu:g} NTU",
                              "everything downstream; lets chlorine reach the microbes",
                              f"settling {q_m3h / trig.settling_rate_m_h:,.0f} m², "
                              f"filters {q_m3h / trig.filter_rate_m_h:,.0f} m²"))
    fe, mn = w.get("Fe"), w.get("Mn")
    if fe > trig.iron_mg_l or mn > trig.manganese_mg_l:
        out.units.append(Unit("iron/manganese oxidation and filtration", f"Fe {fe:g}, Mn {mn:g} mg/L",
                              "deposits in mains, coloured water, meters",
                              f"pressure filters {q_m3h / trig.iron_filter_rate_m_h:,.0f} m²; "
                              f"oxidant ≈ {0.6 * fe + 1.3 * mn:.2f} mg/L as Cl₂"))
    if out.lsi_warm > trig.lsi_scale:
        out.units.append(Unit("scale control", f"LSI {out.lsi_warm:+.2f} at {trig.warm_network_c:g} °C ({describe_lsi(out.lsi_warm)})",
                              "pumps, valves, small pipes",
                              f"antiscalant {trig.antiscalant_mg_l:g} mg/L = {trig.antiscalant_mg_l * q_m3h * 24 / 1000:.1f} kg/day, "
                              f"or lower the pH by {out.lsi_warm:.2f}"))
    elif out.lsi_cold < trig.lsi_corrosive:
        out.units.append(Unit("corrosion control", f"LSI {out.lsi_cold:+.2f} ({describe_lsi(out.lsi_cold)})",
                              "metal mains, fittings, service lines",
                              f"raise the pH by about {-out.lsi_cold:.2f} (lime or caustic)"))
    dose = src.chlorine_demand_mg_l + trig.residual_target_mg_l
    out.chlorine_kg_day = dose * q_m3h * 24 / 1000
    out.units.append(Unit("chlorination", "always", "the water itself, all the way to the far end",
                          f"{dose:.1f} mg/L = {out.chlorine_kg_day:.1f} kg/day of chlorine"))
    return out


def residual_after(hours: float, start_mg_l: float, decay_per_day: float) -> float:
    """Free chlorine left after ``hours`` in the pipes and tanks (first-order decay)."""
    return start_mg_l * math.exp(-decay_per_day * hours / 24.0)


def max_age_for_residual(trig: Triggers | None = None) -> float:
    """Hours the water can travel before the residual falls to the minimum."""
    trig = trig or Triggers()
    return 24.0 * math.log(trig.residual_target_mg_l / trig.residual_min_mg_l) / trig.chlorine_decay_per_day


def blend(parts: list[tuple[WaterAnalysis, float]], name: str = "blend") -> WaterAnalysis:
    """Flow-weighted mix. Ions and temperature mix linearly; pH is mixed as
    hydrogen-ion activity, an approximation that ignores carbonate buffering."""
    total = sum(q for _, q in parts if q > 0)
    if total <= 0:
        raise ValueError("Nothing to blend")
    ions: dict[str, float] = {}
    h = t = si = 0.0
    for w, q in parts:
        if q <= 0:
            continue
        f = q / total
        for k, v in w.ions.items():
            ions[k] = ions.get(k, 0.0) + v * f
        h += f * 10 ** (-w.ph)
        t += f * w.temperature_c
        si += f * w.silica
    return WaterAnalysis(name, -math.log10(h), t, ions, si)


# Made-up raw waters for the examples.
def example_well() -> SourceWater:
    return SourceWater(WaterAnalysis("aquifer (made up)", 7.45, 24.0,
                                     {"Ca": 92, "Mg": 24, "Na": 38, "K": 4, "Fe": 0.45, "Mn": 0.06,
                                      "HCO3": 330, "SO4": 70, "Cl": 42, "NO3": 9},
                                     silica=38), turbidity_ntu=0.8, sand_mg_l=12, chlorine_demand_mg_l=0.6)


def example_dam() -> SourceWater:
    return SourceWater(WaterAnalysis("reservoir (made up)", 7.0, 18.0,
                                     {"Ca": 14, "Mg": 4, "Na": 9, "K": 2, "Fe": 0.15, "Mn": 0.04,
                                      "HCO3": 52, "SO4": 12, "Cl": 10, "NO3": 2},
                                     silica=12), turbidity_ntu=35, sand_mg_l=0, chlorine_demand_mg_l=1.5)
