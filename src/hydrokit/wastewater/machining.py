"""Treatment of machining wastewater (cutting fluids, lubricants, wash water,
sometimes acids) for discharge to the municipal sewer, and storage of the
sludge and waste oil collected by an authorised contractor.

    wastewater cistern (equalisation)
      → oil separator (free oil, Stokes' law)       → waste-oil tank
      → pH neutralisation (acid wastes)
      → coagulation / emulsion breaking + flotation  → sludge tank
      → discharge to sewer (checked against NOM-002)

Key physics and chemistry:

* Free oil rises at Stokes' velocity v = g·Δρ·d² / (18·μ). A separator must
  give every droplet of the design size the time to reach the surface:
  area = F·Q / v (F ≈ 1.2–1.75 for turbulence and short-circuiting; for a
  coalescing-plate separator the area is the projected plate area).
* Emulsified oil (soluble cutting fluids) does not separate by gravity. It is
  broken chemically (coagulant + polymer, dose from a jar test) and removed by
  dissolved air flotation (DAF), or by ultrafiltration.
* Neutralising acidity: 1 meq of acidity takes 40 mg NaOH. Acidity is
  measured by titration and reported as mg/L CaCO3 (50 mg per meq).
* Chemical sludge from the coagulant follows the stoichiometry of the metal
  hydroxide formed: FeCl3 → Fe(OH)3 (0.66 kg per kg), alum
  Al2(SO4)3·14H2O → 2 Al(OH)3 (0.26 kg per kg).

Removal efficiencies are typical values that a jar test and the equipment
maker must confirm; they are inputs, not results.
"""

from __future__ import annotations

import tomllib
from dataclasses import dataclass, field
from pathlib import Path

from hydrokit import water
from hydrokit.units import G
from hydrokit.wastewater import limits as nom

MOLAR = {"FeCl3": 162.20, "Fe(OH)3": 106.87, "alum": 594.4, "Al(OH)3": 78.0}
SLUDGE_PER_KG = {
    "ferric chloride": MOLAR["Fe(OH)3"] / MOLAR["FeCl3"],
    "alum": 2 * MOLAR["Al(OH)3"] / MOLAR["alum"],
}
NAOH_G_PER_MEQ = 40.0
CACO3_MG_PER_MEQ = 50.04
NAOH_50_G_PER_L = 762.0  # 50 % w/w NaOH, density ≈ 1.52 kg/L


@dataclass
class Influent:
    flow_m3_day: float
    production_hours: float  # hours a day the wastewater arrives
    free_oil_mg_l: float
    emulsified_oil_mg_l: float = 0.0
    tss_mg_l: float = 0.0
    ph: float = 7.0
    acidity_mg_caco3_l: float | None = None  # from titration to pH ~8.3
    temperature_c: float = 25.0
    metals_mg_l: dict[str, float] = field(default_factory=dict)


@dataclass
class Design:
    treatment_hours: float = 16.0
    equalisation_margin: float = 1.2
    separator: str = "plate"  # "plate" (coalescing) or "gravity" (API type)
    oil_density_kg_m3: float = 870.0
    turbulence_factor: float = 1.5
    free_oil_removal: float = 0.90
    coagulant: str = "ferric chloride"
    coagulant_mg_l: float = 150.0  # from a jar test
    polymer_mg_l: float = 2.0
    daf_loading_m_h: float = 6.0
    daf_oil_removal: float = 0.90  # of the oil reaching the DAF
    daf_tss_removal: float = 0.85
    polishing: str | None = None  # e.g. "organoclay filter" or "ultrafiltration"
    polishing_oil_removal: float = 0.0
    neutralise_to_ph: float = 7.0
    float_solids: float = 0.04  # DAF float, fraction dry solids
    dewatered_solids: float | None = 0.20  # after a filter press or bags; None = no dewatering
    skimmed_oil_water_fraction: float = 0.5
    collection_days: float = 15.0
    storage_margin: float = 1.2
    tss_limit_mg_l: float | None = None  # from the local discharge conditions

    @property
    def droplet_um(self) -> float:
        return 60.0 if self.separator == "plate" else 150.0


@dataclass
class Result:
    treatment_m3h: float
    equalisation_m3: float
    rise_velocity_m_h: float
    separator_area_m2: float
    naoh_kg_day: float
    naoh_50_l_day: float
    coagulant_kg_day: float
    polymer_kg_day: float
    daf_area_m2: float
    effluent_fog_mg_l: float
    effluent_tss_mg_l: float
    waste_oil_l_day: float
    sludge_dry_kg_day: float
    sludge_l_day: float
    oil_tank_l: float
    sludge_tank_l: float
    compliance: list[tuple[str, float, str, bool]]
    warnings: list[str]


def stokes_rise_m_s(droplet_um: float, oil_density: float, temperature_c: float) -> float:
    d = droplet_um * 1e-6
    rho_w = water.density(temperature_c)
    if oil_density >= rho_w:
        raise ValueError("Oil must be lighter than water to rise")
    return G * (rho_w - oil_density) * d * d / (18.0 * water.viscosity(temperature_c))


def equalisation_m3(flow_m3_day: float, inflow_hours: float, treatment_hours: float) -> float:
    """Storage that lets a plant run treatment_hours a day on wastewater that
    arrives evenly during inflow_hours: V = Q·(1 − h_in/h_t)."""
    if treatment_hours < inflow_hours:
        raise ValueError("Treat at least as many hours as the wastewater arrives, or size for the inflow rate")
    return flow_m3_day * (1.0 - inflow_hours / treatment_hours)


def acidity_from_ph(ph: float) -> float:
    """Lower bound of acidity (mg/L CaCO3) from free strong acid only:
    [H+] = 10^−pH mol/L. Buffered wastes need far more: titrate."""
    return 10 ** (-ph) * 1000.0 * CACO3_MG_PER_MEQ


def design(inf: Influent, d: Design) -> Result:
    warns: list[str] = []
    q_day = inf.flow_m3_day
    q_t = q_day / d.treatment_hours
    eq = equalisation_m3(q_day, inf.production_hours, d.treatment_hours) * d.equalisation_margin

    # oil separator
    v = stokes_rise_m_s(d.droplet_um, d.oil_density_kg_m3, inf.temperature_c)
    area = d.turbulence_factor * (q_t / 3600.0) / v
    free_out = inf.free_oil_mg_l * (1 - d.free_oil_removal)
    oil_removed_kg = (inf.free_oil_mg_l - free_out) * q_day / 1000.0
    if inf.emulsified_oil_mg_l > 0.2 * inf.free_oil_mg_l:
        warns.append("Much of the oil is emulsified: gravity separation alone will not meet the limit.")

    # neutralisation
    naoh_kg = 0.0
    if inf.ph < nom.PH_MIN or inf.acidity_mg_caco3_l:
        acidity = inf.acidity_mg_caco3_l
        if acidity is None:
            acidity = acidity_from_ph(inf.ph)
            warns.append("Acidity estimated from pH only (free strong acid): titrate the waste, the real dose is higher.")
        naoh_kg = acidity / CACO3_MG_PER_MEQ * NAOH_G_PER_MEQ * q_day / 1000.0
    if inf.ph > nom.PH_MAX:
        warns.append(f"pH {inf.ph} above {nom.PH_MAX}: acid dosing needed (not sized here).")

    # coagulation + DAF
    coag_kg = d.coagulant_mg_l * q_day / 1000.0
    poly_kg = d.polymer_mg_l * q_day / 1000.0
    daf_area = q_t / d.daf_loading_m_h
    oil_to_daf = free_out + inf.emulsified_oil_mg_l
    fog_daf = oil_to_daf * (1 - d.daf_oil_removal)
    fog_out = fog_daf * (1 - d.polishing_oil_removal)
    tss_out = inf.tss_mg_l * (1 - d.daf_tss_removal)
    target = 0.9 * nom.NOM_002_SEMARNAT_1996["fats_oils"].monthly
    if fog_out > target:
        needed = 1 - target / fog_daf
        warns.append(
            f"Oil after flotation {fog_daf:.0f} mg/L: a polishing stage removing ≥ {needed:.0%} "
            "(organoclay filter, second DAF or ultrafiltration) is needed to stay under 90 % of the limit."
        )

    # sludge (DAF float): oil + solids removed + chemical hydroxide
    if d.coagulant not in SLUDGE_PER_KG:
        raise ValueError(f"Coagulant must be one of {sorted(SLUDGE_PER_KG)}")
    dry = (
        (oil_to_daf - fog_daf) * q_day / 1000.0
        + (inf.tss_mg_l - tss_out) * q_day / 1000.0
        + coag_kg * SLUDGE_PER_KG[d.coagulant]
    )
    solids = d.dewatered_solids or d.float_solids
    sludge_l = dry / solids / 1.02  # sludge density ≈ 1.02 kg/L
    oil_l = oil_removed_kg / (d.oil_density_kg_m3 / 1000.0) / (1 - d.skimmed_oil_water_fraction)

    # compliance
    lim = nom.NOM_002_SEMARNAT_1996
    comp: list[tuple[str, float, str, bool]] = [
        ("Fats and oils, mg/L", fog_out, f"≤ {lim['fats_oils'].monthly:g} (monthly avg.)", fog_out <= lim["fats_oils"].monthly),
        ("pH", d.neutralise_to_ph if naoh_kg else inf.ph, f"{nom.PH_MIN}–{nom.PH_MAX}",
         nom.PH_MIN <= (d.neutralise_to_ph if naoh_kg else inf.ph) <= nom.PH_MAX),
        ("Temperature, °C", inf.temperature_c, f"≤ {nom.TEMPERATURE_MAX_C:g}", inf.temperature_c <= nom.TEMPERATURE_MAX_C),
    ]
    if d.tss_limit_mg_l is not None:
        comp.append(("TSS, mg/L", tss_out, f"≤ {d.tss_limit_mg_l:g} (local conditions)", tss_out <= d.tss_limit_mg_l))
    for metal, value in inf.metals_mg_l.items():
        if metal in lim:
            ok = value <= lim[metal].monthly
            comp.append((f"{metal} (raw), mg/L", value, f"≤ {lim[metal].monthly:g}", ok))
            if not ok:
                warns.append(f"{metal} above the limit: needs hydroxide precipitation at the right pH (not modelled yet).")

    return Result(
        treatment_m3h=q_t,
        equalisation_m3=eq,
        rise_velocity_m_h=v * 3600.0,
        separator_area_m2=area,
        naoh_kg_day=naoh_kg,
        naoh_50_l_day=naoh_kg * 1000.0 / NAOH_50_G_PER_L,
        coagulant_kg_day=coag_kg,
        polymer_kg_day=poly_kg,
        daf_area_m2=daf_area,
        effluent_fog_mg_l=fog_out,
        effluent_tss_mg_l=tss_out,
        waste_oil_l_day=oil_l,
        sludge_dry_kg_day=dry,
        sludge_l_day=sludge_l,
        oil_tank_l=oil_l * d.collection_days * d.storage_margin,
        sludge_tank_l=sludge_l * d.collection_days * d.storage_margin,
        compliance=comp,
        warnings=warns,
    )


def load(path: str | Path) -> tuple[str, Influent, Design]:
    with open(path, "rb") as fh:
        return from_dict(tomllib.load(fh))


def from_dict(cfg: dict) -> tuple[str, Influent, Design]:
    inf = dict(cfg["influent"])
    metals = inf.pop("metals", {})
    return cfg.get("name", "plant"), Influent(**inf, metals_mg_l=metals), Design(**cfg.get("design", {}))


def render(name: str, inf: Influent, d: Design) -> str:
    r = design(inf, d)
    sep = "coalescing-plate" if d.separator == "plate" else "gravity (API type)"
    lines = [
        f"# Machining wastewater — {name}",
        "",
        f"{inf.flow_m3_day:g} m³/day arriving over {inf.production_hours:g} h, treated over "
        f"{d.treatment_hours:g} h at {r.treatment_m3h:.2f} m³/h",
        "",
        "## Treatment train",
        f"1. **Wastewater cistern (equalisation)** ≥ {r.equalisation_m3:.1f} m³",
        f"2. **{sep.capitalize()} oil separator** — {d.droplet_um:g} µm droplets rise at "
        f"{r.rise_velocity_m_h:.2f} m/h → separation area ≥ {r.separator_area_m2:.1f} m²; "
        f"free oil {inf.free_oil_mg_l:g} → {inf.free_oil_mg_l * (1 - d.free_oil_removal):.0f} mg/L",
    ]
    if r.naoh_kg_day:
        lines.append(
            f"3. **Neutralisation** to pH {d.neutralise_to_ph:g} — {r.naoh_kg_day:.1f} kg NaOH/day "
            f"({r.naoh_50_l_day:.1f} L/day of 50 % solution)"
        )
    lines += [
        f"{4 if r.naoh_kg_day else 3}. **Coagulation + dissolved air flotation** — {d.coagulant} "
        f"{d.coagulant_mg_l:g} mg/L ({r.coagulant_kg_day:.1f} kg/day), polymer {d.polymer_mg_l:g} mg/L "
        f"({r.polymer_kg_day:.2f} kg/day); DAF ≥ {r.daf_area_m2:.2f} m² at {d.daf_loading_m_h:g} m/h",
    ]
    step = 5 if r.naoh_kg_day else 4
    if d.polishing:
        lines.append(f"{step}. **{d.polishing.capitalize()}** — removes {d.polishing_oil_removal:.0%} of the remaining oil")
        step += 1
    lines += [
        f"{step}. **Discharge to sewer** with sampling point and flow meter",
        "",
        f"## Effluent against {nom.NAME}",
        "",
        "| Parameter | Effluent | Limit | |",
        "|---|---|---|---|",
    ]
    for label, value, limit, ok in r.compliance:
        lines.append(f"| {label} | {value:.1f} | {limit} | {'ok' if ok else '**exceeds**'} |")
    state = f"dewatered to {d.dewatered_solids:.0%} solids" if d.dewatered_solids else f"DAF float at {d.float_solids:.0%} solids"
    lines += [
        "",
        "## Residues for the authorised contractor",
        f"- Waste oil: {r.waste_oil_l_day:.0f} L/day (skimmed, ~{d.skimmed_oil_water_fraction:.0%} water) → "
        f"tank ≥ {r.oil_tank_l:,.0f} L for {d.collection_days:g} days",
        f"- Sludge: {r.sludge_dry_kg_day:.1f} kg dry solids/day, {state}: {r.sludge_l_day:.0f} L/day → "
        f"tank ≥ {r.sludge_tank_l:,.0f} L for {d.collection_days:g} days",
        "",
        "Removal efficiencies and doses are typical values: confirm them with a jar test and the",
        "equipment maker. Oily sludge and waste oil are hazardous wastes: store and hand them over",
        "under the applicable regulation.",
    ]
    if r.warnings:
        lines += ["", "## Warnings"] + [f"- {w}" for w in r.warnings]
    return "\n".join(lines)
