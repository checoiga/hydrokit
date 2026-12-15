"""Treatment-train proposal and report for a raw water analysis.

Two purposes:

* "potable"   raw well water made fit for human use and consumption: filter,
              soften and chlorinate, with RO only on part of the flow when a
              dissolved parameter exceeds the drinking-water limit. Targets
              default to NOM-127-SSA1-2021.
* "purified"  bottled/purified water: everything goes through RO, then UV.

Input file (TOML):

    name = "Hypothetical well"
    pH = 7.6
    temperature_c = 25
    SiO2 = 30
    TDS = 820             # optional, measured
    free_chlorine = 0

    [ions]                # mg/L of each ion
    Ca = 120
    ...

    [design]              # all optional
    purpose = "potable"   # or "purified"
    flow_m3h = 2.0
    hours_per_day = 20
    hardness_target = 300 # mg/L CaCO3, stricter than the limit if wanted
    antiscalant = true
"""

from __future__ import annotations

import tomllib
from dataclasses import dataclass, field
from pathlib import Path

from hydrokit.treatment import chlorination, filtration, ro, scaling, softener
from hydrokit.treatment.analysis import WaterAnalysis
from hydrokit.treatment.standards import NOM_127_SSA1_2021, DrinkingWaterLimits

SAFETY = 0.9  # blend to 90 % of a limit, not to the limit itself


@dataclass
class Design:
    purpose: str = "potable"
    flow_m3h: float = 1.0
    hours_per_day: float = 20.0
    hardness_target: float | None = None  # default: the limit
    tds_target: float | None = None  # default: the limit (potable) / none (purified)
    chlorine_residual: float = 1.0
    chlorine_demand: float | None = None  # measured; None = estimated
    antiscalant: bool = True
    ro_recovery: float | None = None
    regeneration_days: float = 1.0  # softener cycle; 2–4 days suits small residential units

    def __post_init__(self) -> None:
        if self.purpose not in ("potable", "purified"):
            raise ValueError("purpose must be 'potable' or 'purified'")


@dataclass
class Step:
    name: str
    reason: str
    details: list[str] = field(default_factory=list)


def load(path: str | Path) -> tuple[WaterAnalysis, Design]:
    with open(path, "rb") as fh:
        return from_dict(tomllib.load(fh))


def from_dict(data: dict) -> tuple[WaterAnalysis, Design]:
    return WaterAnalysis.from_dict(data), Design(**data.get("design", {}))


def _filter_line(f: filtration.FilterDesign) -> str:
    n = f"{f.tanks} × " if f.tanks > 1 else ""
    return f"{n}{f.tank_diameter_in}\" tank, {f.service_rate_m_h:.1f} m/h, backwash {f.backwash_m3h:.1f} m³/h"


def _softener_step(w: WaterAnalysis, d: Design, fraction: float, reason: str) -> Step:
    q = d.flow_m3h * fraction
    s = softener.size_softener(
        w.total_hardness, q * d.hours_per_day, days_between_regenerations=d.regeneration_days, peak_flow_m3_per_h=q
    )
    split = f"{fraction:.0%} of the flow ({q:.2f} m³/h), blended with the rest; " if fraction < 0.999 else ""
    return Step(
        "Softener",
        reason,
        [
            split
            + f"{s.resin_ft3:g} ft³ resin, regenerates every {s.days_between_regenerations:.1f} d, "
            f"{s.salt_per_month_kg:.0f} kg salt/month"
        ]
        + s.notes,
    )


def _ro_step(w: WaterAnalysis, d: Design, fraction: float, reason: str, soften_first: bool) -> Step:
    limits = ro.ScalingLimits.with_antiscalant() if d.antiscalant else ro.ScalingLimits()
    feed = w.scaled(1.0, w.name)
    if soften_first:
        na_gain = (feed.meq("Ca") + feed.meq("Mg")) * 22.99
        feed.ions = {**feed.ions, "Ca": 0.5, "Mg": 0.2, "Na": feed.get("Na") + na_gain}
    r = d.ro_recovery or min(0.80, ro.max_recovery(feed, limits=limits) or 0.5)
    q = d.flow_m3h * fraction
    p = ro.project(feed, q, recovery=r, limits=limits)
    split = f"{fraction:.0%} of the flow ({q:.2f} m³/h), blended with the rest; " if fraction < 0.999 else ""
    return Step(
        "Reverse osmosis",
        reason,
        [
            split + f"recovery {p.recovery:.0%}: feed {p.feed_m3h:.2f} m³/h, "
            f"concentrate {p.concentrate_m3h:.2f} m³/h",
            f"{p.elements} × {p.element_model} elements at {p.flux_lmh:.1f} L/m²·h",
            f"permeate ≈ {p.permeate_tds:.0f} mg/L TDS; concentrate {p.concentrate_tds:.0f} mg/L, "
            f"LSI {p.concentrate_lsi:+.2f}, silica {p.silica_saturation:.0%} of saturation",
        ]
        + p.warnings,
    )


def propose(w: WaterAnalysis, d: Design, limits: DrinkingWaterLimits = NOM_127_SSA1_2021) -> list[Step]:
    """A rule-based treatment train. Each step says why it is there."""
    steps: list[Step] = []
    hardness_target = d.hardness_target if d.hardness_target is not None else limits.hardness_caco3
    if d.purpose == "potable":
        tds_target = d.tds_target if d.tds_target is not None else limits.tds
    else:
        tds_target = d.tds_target

    # 1. iron and manganese
    fe, mn = w.get("Fe"), w.get("Mn")
    oxidise = fe > limits.iron or mn > limits.manganese
    if oxidise:
        f = filtration.media_filter(d.flow_m3h, service_rate_m_h=10.0)
        steps.append(
            Step(
                "Pre-chlorination + catalytic filter",
                f"Fe {fe:.2f} / Mn {mn:.2f} mg/L above {limits.iron} / {limits.manganese}",
                [_filter_line(f), f"oxidant demand ≈ {chlorination.estimated_demand(fe, mn, 0):.2f} mg/L Cl2"],
            )
        )

    # 2. suspended solids
    steps.append(
        Step("Multimedia filter", "Suspended solids and turbidity", [_filter_line(filtration.media_filter(d.flow_m3h))])
    )

    # 3. does anything dissolved need RO?
    ro_reasons, ro_fraction = [], 0.0
    if d.purpose == "purified":
        ro_reasons.append("purified water")
        ro_fraction = 1.0
    else:
        checks = [
            ("TDS", w.tds, tds_target),
            ("sulfate", w.get("SO4"), limits.sulfate),
            ("nitrate as NO3", w.get("NO3"), limits.nitrate_no3),
        ]
        for label, value, limit in checks:
            if value > limit:
                ro_reasons.append(f"{label} {value:.0f} above {limit:.0f} mg/L")
                # RO permeate carries ~2 % of each species
                ro_fraction = max(ro_fraction, chlorination.blend_fraction(value, 0.02 * value, SAFETY * limit))

    needs_ro = ro_fraction > 0
    if needs_ro and (w.free_chlorine > 0 or oxidise):
        c = filtration.carbon_filter(d.flow_m3h * ro_fraction, ebct_min=4.0)
        steps.append(
            Step(
                "Activated carbon",
                "Removes chlorine ahead of the RO membranes",
                [_filter_line(c) + f", {c.bed_volume_l:.0f} L carbon, EBCT {c.ebct_min:.1f} min"],
            )
        )

    # 4. hardness
    soften_for_ro = False
    if needs_ro:
        limits_ro = ro.ScalingLimits.with_antiscalant() if d.antiscalant else ro.ScalingLimits()
        soften_for_ro = ro.max_recovery(w, limits=limits_ro) < 0.5
    hardness_after_ro = w.total_hardness * (1 - ro_fraction) + 0.02 * w.total_hardness * ro_fraction
    if hardness_after_ro > hardness_target or soften_for_ro:
        if soften_for_ro:
            frac = max(ro_fraction, chlorination.blend_fraction(w.total_hardness, 5.0, SAFETY * hardness_target))
            reason = f"Hardness {w.total_hardness:.0f} mg/L CaCO3 would scale the RO"
        else:
            frac = chlorination.blend_fraction(w.total_hardness, 5.0, SAFETY * hardness_target)
            reason = f"Hardness {w.total_hardness:.0f} above {hardness_target:.0f} mg/L CaCO3"
        steps.append(_softener_step(w, d, frac, reason))

    # 5. reverse osmosis
    if needs_ro:
        steps.append(_ro_step(w, d, ro_fraction, ", ".join(ro_reasons), soften_for_ro))

    # 6. disinfection
    if d.purpose == "potable":
        demand = d.chlorine_demand if d.chlorine_demand is not None else chlorination.estimated_demand()
        c = chlorination.design(
            d.flow_m3h, d.hours_per_day, demand_mg_l=demand, residual_mg_l=d.chlorine_residual
        )
        steps.append(
            Step(
                "Chlorination",
                f"Free residual {d.chlorine_residual:g} mg/L (limits {limits.free_chlorine_min}–"
                f"{limits.free_chlorine_max} mg/L, {limits.name})",
                [
                    f"dose {c.dose_mg_l:.2f} mg/L "
                    + ("(measured demand)" if d.chlorine_demand is not None else "(estimated demand: run a jar test)"),
                    f"{c.product_per_day:.2f} {c.product_unit} of {c.product}"
                    + (f", dosing pump ≈ {c.dosing_pump_l_h:.2f} L/h neat" if c.dosing_pump_l_h else ""),
                    f"contact tank ≥ {c.contact_volume_m3:.2f} m³ for CT {c.ct:.0f} mg·min/L "
                    f"({c.contact_minutes:.0f} min at {d.chlorine_residual:g} mg/L, poorly baffled)",
                ],
            )
        )
    else:
        steps.append(Step("UV disinfection", "Final barrier for purified water"))
    return steps


def render(w: WaterAnalysis, d: Design, limits: DrinkingWaterLimits = NOM_127_SSA1_2021) -> str:
    lsi = scaling.langelier_or_none(w)
    lsi_line = (
        f"- LSI {lsi:+.2f} ({scaling.describe_lsi(lsi)}), RSI {scaling.ryznar_index(w):.2f}"
        if lsi != float("-inf")
        else "- LSI not defined: no calcium or no alkalinity, so no CaCO3 scaling"
    )
    lines = [
        f"# Water report — {w.name}",
        "",
        "## Analysis",
        f"- pH {w.ph}, {w.temperature_c:.0f} °C, TDS {w.tds:.0f} mg/L"
        + (" (measured)" if w.tds_measured is not None else " (calculated)"),
        f"- Hardness {w.total_hardness:.0f} mg/L CaCO3 (Ca {w.calcium_hardness:.0f}), "
        f"alkalinity {w.alkalinity:.0f} mg/L CaCO3, SiO2 {w.silica:.0f} mg/L",
        f"- Ion balance {w.cations_meq:.2f} / {w.anions_meq:.2f} meq/L ({w.ion_balance_error:+.1f}%)",
        lsi_line,
    ]
    lines += [f"- ⚠ {x}" for x in w.quality_warnings()]

    if d.purpose == "potable":
        lines += ["", f"## Raw water against {limits.name}", "", "| Parameter | Raw | Limit | |", "|---|---|---|---|"]
        rows = [
            ("pH", w.ph, f"{limits.ph_min}–{limits.ph_max}", limits.ph_min <= w.ph <= limits.ph_max),
            ("Hardness, mg/L CaCO3", w.total_hardness, limits.hardness_caco3, w.total_hardness <= limits.hardness_caco3),
            ("TDS, mg/L", w.tds, limits.tds, w.tds <= limits.tds),
            ("Sulfate, mg/L", w.get("SO4"), limits.sulfate, w.get("SO4") <= limits.sulfate),
            ("Iron, mg/L", w.get("Fe"), limits.iron, w.get("Fe") <= limits.iron),
            ("Manganese, mg/L", w.get("Mn"), limits.manganese, w.get("Mn") <= limits.manganese),
            ("Nitrate as NO3, mg/L", w.get("NO3"), round(limits.nitrate_no3, 1), w.get("NO3") <= limits.nitrate_no3),
            ("Fluoride, mg/L", w.get("F"), limits.fluoride, w.get("F") <= limits.fluoride),
        ]
        for label, value, limit, ok in rows:
            lines.append(f"| {label} | {value:.4g} | {limit} | {'ok' if ok else '**exceeds**'} |")
        if not limits.ph_min <= w.ph <= limits.ph_max:
            lines.append("")
            lines.append("⚠ pH outside the limits: add pH adjustment (not sized by this tool yet).")
        if w.get("F") > limits.fluoride:
            lines.append("")
            lines.append("⚠ Fluoride above the limit: needs RO or activated alumina (not sized by this tool yet).")

    purpose = "drinking water" if d.purpose == "potable" else "purified water"
    lines += ["", f"## Proposed train for {d.flow_m3h:g} m³/h of {purpose}", ""]
    for i, s in enumerate(propose(w, d, limits), 1):
        lines.append(f"{i}. **{s.name}** — {s.reason}")
        lines += [f"   - {x}" for x in s.details]
    lines += [
        "",
        f"Targets default to {limits.name}; check the official text and the microbiological,",
        "metal and by-product limits, which this report does not cover.",
    ]
    return "\n".join(lines)
