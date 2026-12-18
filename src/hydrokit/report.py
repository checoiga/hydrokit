"""Markdown reports of a generated city, its simulation and its treatment."""

from __future__ import annotations

import math

from hydrokit.city import City, pipe_inventory
from hydrokit.simulate import Run
from hydrokit.treatment import plant as tp
from hydrokit.treatment.scaling import describe_lsi, langelier_or_none


def design_lines(city: City) -> list[str]:
    s, cr, net = city.spec, city.criteria, city.net
    q_avg = cr.average_lps(s.population)
    lines = [f"# Water supply of a made-up city of {s.population:,} people (seed {s.seed})", "",
             "## City",
             f"- {city.side_m / 1000:.1f} × {city.side_m / 1000:.1f} km street grid, blocks of {s.block_m:.0f} m, "
             f"{sum(1 for j in net.junctions() if j.service)} junctions, {net.pipe_length_km():.1f} km of pipe.",
             f"- Ground from {min(j.elevation for j in net.junctions() if j.service):.0f} to "
             f"{max(j.elevation for j in net.junctions() if j.service):.0f} m.",
             f"- Use {cr.per_capita_lpd:.0f} L/person/day, losses {cr.loss_fraction:.0%} of production: "
             f"average {q_avg:.0f} L/s, max day {q_avg * cr.max_day_factor:.0f} L/s, "
             f"peak hour {q_avg * cr.max_day_factor * cr.peak_factor:.0f} L/s.",
             f"- Pressure wanted: {cr.min_pressure_m:.0f}–{cr.max_pressure_m:.0f} m at every junction.", ""]
    lines += ["## Wells", "",
              "| Well | Junction | Static level | Specific capacity | Duty | Pump (KOR) | Motor |",
              "|---|---|---|---|---|---|---|"]
    for w in city.wells:
        lines.append(f"| {w.id} | {w.junction} | {w.static_depth_m:.0f} m deep | {w.specific_capacity:.1f} L/s/m | "
                     f"{w.duty_lps:.1f} L/s at {w.duty_head_m:.0f} m | {w.pump} ({w.hp:g} HP) | {w.motor} |")
    lines.append("")
    lines += ["## Storage and the plant", ""]
    lines += [f"- {n}" for n in city.notes]
    if city.plant_tank:
        lines.append(f"- Dam storage assumed: {city.dam_storage_m3 / 1e6:.1f} hm³ "
                     f"({city.dam_storage_m3 / (city.plant_lps * 86.4):.0f} days of the plant's flow).")
    lines += ["", "## Pipes", "", "| Diameter | Length |", "|---|---|"]
    for d, km in pipe_inventory(net).items():
        lines.append(f"| {d} mm | {km:.2f} km |")
    lines += ["", f"Design: {city.design_rounds} sizing rounds; peak hour with the tanks at 30 % gives "
              f"{city.design_min_pressure_m:.1f} m at the worst junction.", ""]
    return lines


def simulation_lines(city: City, run: Run, every_h: float = 1.0) -> list[str]:
    cr = city.criteria
    tanks = [t.id for t in city.net.tanks()]
    lines = ["## Simulation", "",
             "| Hour | Demand L/s | Pumps on | " + " | ".join(f"{t} %" for t in tanks)
             + " | Min pressure m | Max pressure m | People below min | kW |",
             "|---" * (7 + len(tanks)) + "|"]
    stride = max(1, round(every_h / run.step_h))
    for st in run.steps[::stride]:
        on = sum(1 for q in st.pumped_lps.values() if q > 1e-6)
        lines.append(f"| {st.hour:5.1f} | {st.demand_lps:.0f} | {on} | "
                     + " | ".join(f"{100 * st.tank_fraction[t]:.0f}" for t in tanks)
                     + f" | {st.min_pressure_m:.1f} | {st.max_pressure_m:.1f} | {st.low_population:,.0f} | {st.power_kw:.0f} |")
    worst = run.worst()
    high = max(run.steps, key=lambda st: st.max_pressure_m)
    ok = run.guarantee() >= 0.999
    lines += ["",
              f"- Supply guarantee: **{100 * run.guarantee():.2f} %** of person-hours at ≥ {cr.min_pressure_m:.0f} m "
              f"({run.hours_with_low_pressure():.2f} h with someone below). {'PASS' if ok else 'FAIL'}.",
              f"- Worst moment: {worst.min_pressure_m:.1f} m at {worst.min_pressure_node}, hour {worst.hour:.2f}.",
              f"- Highest pressure: {high.max_pressure_m:.1f} m at hour {high.hour:.2f}"
              + (" — above the maximum: this part of the city needs its own pressure zone or reducing valves."
                 if high.max_pressure_m > cr.max_pressure_m else "."),
              f"- Water delivered {run.supplied_m3:,.0f} m³; pumping energy {run.energy_kwh:,.0f} kWh "
              f"= {run.kwh_per_m3:.3f} kWh/m³.",
              f"- Plant water not taken (clear-water tank full): {run.spilled_m3:,.0f} m³.",
              f"- Hours each well ran: " + ", ".join(f"{pid.split('_')[0]} {h:.1f}" for pid, h in run.pump_hours().items()),
              f"- Steps where the solver did not converge: {sum(1 for st in run.steps if not st.converged)}.", ""]
    return lines


def treatment_lines(city: City, run: Run, well: tp.SourceWater | None = None,
                    dam: tp.SourceWater | None = None, trig: tp.Triggers | None = None) -> list[str]:
    trig = trig or tp.Triggers()
    well = well or tp.example_well()
    dam = dam or tp.example_dam()
    hours = len(run.steps) * run.step_h
    well_m3 = sum(run.produced_m3().values())
    plant_m3 = max(city.plant_lps * 3.6 * hours - run.spilled_m3, 0.0)
    lines = ["## Treatment: protecting the installation", ""]
    parts = []
    for src, q_design, m3, where in ((well, sum(w.duty_lps for w in city.wells), well_m3, "at the wells"),
                                     (dam, city.plant_lps, plant_m3, "at the plant")):
        if q_design <= 0:
            continue
        res = tp.train(src, q_design, trig)
        parts.append((src.analysis, m3))
        lines += [f"### {src.analysis.name}, {where} ({q_design:.0f} L/s design)", "",
                  f"Langelier index {res.lsi_cold:+.2f} at {src.analysis.temperature_c:g} °C, "
                  f"{res.lsi_warm:+.2f} at {max(trig.warm_network_c, src.analysis.temperature_c):g} °C.", "",
                  "| Step | Why | Protects | Size |", "|---|---|---|---|"]
        lines += [f"| {u.step} | {u.reason} | {u.protects} | {u.sizing} |" for u in res.units]
        lines.append("")
    if len([p for p in parts if p[1] > 0]) > 1:
        b = tp.blend(parts)
        lsi = langelier_or_none(b)
        share = parts[0][1] / sum(m for _, m in parts)
        lines += [f"Blend in the network ({share:.0%} well water by the simulated volumes): "
                  f"pH {b.ph:.2f}, Langelier index {lsi:+.2f} ({describe_lsi(lsi)}).", ""]
    tanks = city.net.tanks()
    vol = sum(t.capacity_m3 for t in tanks if not t.supply_lps)
    turnover = vol / (run.supplied_m3 / hours) if run.supplied_m3 else math.nan
    lines += [f"- Chlorine leaves at {trig.residual_target_mg_l:g} mg/L and decays {trig.chlorine_decay_per_day:g}/day: "
              f"water older than {tp.max_age_for_residual(trig):.0f} h falls below {trig.residual_min_mg_l:g} mg/L.",
              f"- The elevated tanks turn over in about {turnover:.1f} h at the simulated demand "
              f"(an estimate; water age through the pipes is a later stage).", ""]
    return lines
