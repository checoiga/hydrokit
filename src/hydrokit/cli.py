"""hydrokit command line.

    hydrokit water report examples/water/hypothetical_well_potable.toml
    hydrokit water chlorine --flow 10 --hours 18 --demand 0.8 --residual 1.0
    hydrokit pump npsh --altitude 1600 --static -3 --loss 0.8 --temp 25 --npshr 4
    hydrokit well report examples/pumping/well_to_tank.toml
    hydrokit house report examples/building/house_three_bathrooms.toml
    hydrokit house demand --full 3 --half 1 --kitchens 1 --washers 1 --hose-bibbs 1
    hydrokit wastewater report examples/wastewater/machining_shop.toml
    hydrokit gui            # all of the above in the browser
    hydrokit well lateral --flow 20 --pressure 3 --count 10 --spacing 12 --diameters 32 40 50 63
    hydrokit spray station examples/spray/panel_rinse_multistage_turbo.toml
    hydrokit spray design examples/rinse_design/pallet_both_sides_with_pocket.toml
    hydrokit spray optimize examples/rinse_design/pallet_both_sides_with_pocket.toml
    hydrokit spray compare examples/spray/*.toml
    hydrokit spray nozzle hp:25030 --pressure 100
    hydrokit spray impact turbo:030:20 --pressure 15 --distances 10 25 50
    hydrokit spray manifold --nozzle hp:40010 --pressure 100 --count 8 --spacing 0.12
"""

from __future__ import annotations

import argparse
from pathlib import Path
import sys

from hydrokit.building import booster
from hydrokit.building.fixtures import Dwelling
from hydrokit.hydraulics import pumps
from hydrokit.pumping import irrigation, well
from hydrokit.spray import designer, impact, manifold, nozzles, optimize, station
from hydrokit.treatment import chlorination, report
from hydrokit.wastewater import machining


# ---- water ------------------------------------------------------------------


def _water_report(args: argparse.Namespace) -> int:
    w, d = report.load(args.file)
    print(report.render(w, d))
    return 0


def _water_chlorine(args: argparse.Namespace) -> int:
    c = chlorination.design(
        args.flow, args.hours, demand_mg_l=args.demand, residual_mg_l=args.residual,
        product=args.product, ct_target=args.ct, baffling=args.baffling,
    )
    print(f"Dose {c.dose_mg_l:.2f} mg/L → {c.chlorine_kg_day:.3f} kg Cl2/day")
    print(f"{c.product}: {c.product_per_day:.2f} {c.product_unit}")
    if c.dosing_pump_l_h is not None:
        print(f"Dosing pump (neat product): {c.dosing_pump_l_h:.3f} L/h")
    print(f"Contact: {c.contact_minutes:.0f} min at {args.residual:g} mg/L → tank ≥ {c.contact_volume_m3:.2f} m³ "
          f"({args.baffling} baffling)")
    return 0


# ---- pumps ------------------------------------------------------------------


def _pump_npsh(args: argparse.Namespace) -> int:
    p_atm = pumps.atmospheric_pressure_bar(args.altitude)
    a = pumps.npsh_available_m(p_atm, args.static, args.loss, args.temp)
    print(f"Atmospheric pressure at {args.altitude:g} m: {p_atm:.3f} bar")
    print(f"NPSH available: {a:.2f} m")
    if args.npshr is not None:
        m = pumps.cavitation_margin_m(a, args.npshr)
        print(f"Margin over NPSHr + 0.5 m: {m:+.2f} m → {'OK' if m >= 0 else 'CAVITATION RISK'}")
        return 0 if m >= 0 else 1
    return 0


# ---- wells and irrigation ----------------------------------------------------


def _well_report(args: argparse.Namespace) -> int:
    print(well.render(well.load(args.file)))
    return 0


def _well_lateral(args: argparse.Namespace) -> int:
    spr = irrigation.Sprinkler("sprinkler", args.flow, args.pressure)
    d, res = irrigation.smallest_diameter(spr, args.count, args.spacing, args.diameters,
                                          elevation_change_m=args.slope)
    print(f"Smallest diameter meeting the 20 % rule: {d:g} mm")
    print(f"Flow {res.flow_lpm:.0f} L/min, friction {res.friction_m:.2f} m, inlet {res.inlet_pressure_bar:.2f} bar, "
          f"variation {res.pressure_variation:.0%}, velocity {res.velocity_m_s:.2f} m/s")
    return 0


# ---- buildings ----------------------------------------------------------------


def _house_report(args: argparse.Namespace) -> int:
    print(booster.render(*booster.load(args.file)))
    return 0


def _house_demand(args: argparse.Namespace) -> int:
    home = Dwelling(
        full_bathrooms=args.full, half_bathrooms=args.half, kitchen_sinks=args.kitchens,
        dishwashers=args.dishwashers, clothes_washers=args.washers, laundry_sinks=args.laundry,
        hose_bibbs_in_use=args.hose_bibbs, irrigation_lpm=args.irrigation,
    )
    print(f"{home.wsfu:.1f} wsfu → {home.intermittent_lpm:.0f} L/min intermittent"
          f" + {home.continuous_lpm:.0f} L/min continuous = {home.peak_lpm:.0f} L/min peak")
    return 0


# ---- wastewater ---------------------------------------------------------------


def _wastewater_report(args: argparse.Namespace) -> int:
    name, inf, d = machining.load(args.file)
    print(machining.render(name, inf, d))
    ok = all(c[3] for c in machining.design(inf, d).compliance)
    return 0 if ok or not args.strict else 1


# ---- graphical interface -------------------------------------------------------


def _gui(args: argparse.Namespace) -> int:
    from hydrokit.gui import server

    server.run(port=args.port, open_browser=not args.no_browser)
    return 0


# ---- spray ------------------------------------------------------------------


def _spray_station(args: argparse.Namespace) -> int:
    result = station.evaluate(station.load(args.config))
    print(station.report(result))
    return 1 if args.strict and result.warnings else 0


def _spray_design(args: argparse.Namespace) -> int:
    d = designer.design(designer.load(args.config))
    print(designer.render(d))
    if args.station_out and d.best is not None:
        Path(args.station_out).write_text(designer.station_toml(d), encoding="utf-8")
    return 0 if d.best is not None else 1


def _spray_optimize(args: argparse.Namespace) -> int:
    import tomllib
    cfg = tomllib.loads(Path(args.config).read_text(encoding="utf-8"))
    kw = optimize.from_dict(cfg)
    if args.distance_from is not None and args.distance_to is not None:
        kw["distance_range"] = (args.distance_from, args.distance_to)
    for k in ("zones", "seed", "steps"):
        if getattr(args, k) is not None:
            kw[k] = getattr(args, k)
    s = optimize.search(designer.from_dict(cfg), **kw,
                        progress=lambda n, t: print(f"  {n}: {t.point.distance_m * 100:.0f} cm, "
                                                   f"{t.point.pipes} pipes, {t.point.bars} directions → "
                                                   + (f"{t.shaft_kw:.1f} kW" if t.ok else "fails"),
                                                   file=sys.stderr))
    print(optimize.render(s))
    return 0 if s.best is not None else 1


def _spray_compare(args: argparse.Namespace) -> int:
    print(station.comparison_table([station.evaluate(station.load(p)) for p in args.configs]))
    return 0


def _spray_impact(args: argparse.Namespace) -> int:
    n = nozzles.parse(args.spec)
    print(f"{n.name} at {args.pressure:g} bar")
    print("| distance cm | peak impact bar | mean impact bar |")
    print("|---|---|---|")
    for d, peak, mean in impact.impact_profile(n, args.pressure, [x / 100 for x in args.distances]):
        print(f"| {d * 100:.0f} | {peak:.3f} | {mean:.4f} |")
    return 0


def _spray_manifold(args: argparse.Namespace) -> int:
    n = nozzles.parse(args.nozzle)
    q = n.flow(args.pressure)
    r = manifold.size(n.k, args.count, args.spacing, q, args.feed, args.schedule, min_nominal=args.min_size)
    print(f"{args.count} × {n.name} at {args.pressure:g} bar ({q:.2f} L/min each), spaced {args.spacing * 100:g} cm")
    print(f"Bar pipe: {r.nominal} schedule {args.schedule} ({r.diameter_mm:g} mm), {args.feed}-fed")
    print(f"Inlet {r.inlet_flow_lpm:.1f} L/min at {r.inlet_velocity_m_s:.1f} m/s and {r.inlet_pressure_bar:.2f} bar; "
          f"{r.flow_variation:.1%} flow difference between nozzles")
    print(f"Bar length: {((args.count - 1) * args.spacing + 0.10) * 100:.0f} cm including 5 cm at each end")
    for w in r.warnings:
        print("Warning:", w)
    return 0


def _spray_nozzle(args: argparse.Namespace) -> int:
    n = nozzles.parse(args.spec)
    q = n.flow(args.pressure)
    print(f"{n.name}: K = {n.k:.3f} L/min/√bar")
    print(f"At {args.pressure:g} bar: {q:.2f} L/min, jet {nozzles.jet_velocity(args.pressure):.0f} m/s, "
          f"impact {nozzles.impact_force(q, args.pressure):.1f} N")
    if n.max_pressure_bar and args.pressure > n.max_pressure_bar:
        print(f"Warning: above the {n.max_pressure_bar:.0f} bar rating")
    return 0


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="hydrokit", description=__doc__,
                                     formatter_class=argparse.RawDescriptionHelpFormatter)
    top = parser.add_subparsers(dest="area", required=True)

    water = top.add_parser("water", help="water treatment").add_subparsers(dest="cmd", required=True)
    p = water.add_parser("report", help="analysis check and treatment train from a TOML file")
    p.add_argument("file")
    p.set_defaults(func=_water_report)
    p = water.add_parser("chlorine", help="chlorination dose, product and contact tank")
    p.add_argument("--flow", type=float, required=True, help="m³/h")
    p.add_argument("--hours", type=float, default=24.0, help="operating hours per day")
    p.add_argument("--demand", type=float, default=0.5, help="chlorine demand, mg/L")
    p.add_argument("--residual", type=float, default=1.0, help="free residual wanted, mg/L")
    p.add_argument("--product", default="sodium hypochlorite 13%",
                   choices=sorted(chlorination.LIQUID_G_PER_L) + sorted(chlorination.SOLID_FRACTION))
    p.add_argument("--ct", type=float, default=15.0, help="CT target, mg·min/L")
    p.add_argument("--baffling", default="poor", choices=sorted(chlorination.BAFFLING))
    p.set_defaults(func=_water_chlorine)

    pump = top.add_parser("pump", help="pump checks").add_subparsers(dest="cmd", required=True)
    p = pump.add_parser("npsh", help="NPSH available and cavitation margin")
    p.add_argument("--altitude", type=float, default=0.0, help="m above sea level (open tank)")
    p.add_argument("--static", type=float, required=True, help="liquid level above pump inlet, m (negative = lift)")
    p.add_argument("--loss", type=float, default=0.0, help="suction line losses, m")
    p.add_argument("--temp", type=float, default=20.0, help="°C")
    p.add_argument("--npshr", type=float, help="NPSH required by the pump, m")
    p.set_defaults(func=_pump_npsh)

    wl = top.add_parser("well", help="well pumping and irrigation").add_subparsers(dest="cmd", required=True)
    p = wl.add_parser("report", help="TDH, pipes, irrigation and pump candidates from a TOML file")
    p.add_argument("file")
    p.set_defaults(func=_well_report)
    p = wl.add_parser("lateral", help="smallest lateral diameter for a row of sprinklers")
    p.add_argument("--flow", type=float, required=True, help="L/min per sprinkler")
    p.add_argument("--pressure", type=float, required=True, help="sprinkler pressure, bar")
    p.add_argument("--count", type=int, required=True)
    p.add_argument("--spacing", type=float, required=True, help="m")
    p.add_argument("--slope", type=float, default=0.0, help="elevation change along the lateral, m (+ uphill)")
    p.add_argument("--diameters", type=float, nargs="+", default=[26.6, 35.1, 40.9, 52.5, 62.7],
                   help="internal diameters to try, mm")
    p.set_defaults(func=_well_lateral)

    hs = top.add_parser("house", help="dwelling demand and constant-pressure booster").add_subparsers(
        dest="cmd", required=True)
    p = hs.add_parser("report", help="demand, set point, pump and drive from a TOML file")
    p.add_argument("file")
    p.set_defaults(func=_house_report)
    p = hs.add_parser("demand", help="peak demand from fixture counts")
    p.add_argument("--full", type=int, default=0, help="full bathrooms (WC + lavatory + shower)")
    p.add_argument("--half", type=int, default=0, help="half bathrooms (WC + lavatory)")
    p.add_argument("--kitchens", type=int, default=1)
    p.add_argument("--dishwashers", type=int, default=0)
    p.add_argument("--washers", type=int, default=0, help="clothes washers")
    p.add_argument("--laundry", type=int, default=0, help="laundry sinks")
    p.add_argument("--hose-bibbs", type=int, default=0, help="hose bibbs in use at the peak")
    p.add_argument("--irrigation", type=float, default=0.0, help="irrigation at the peak, L/min")
    p.set_defaults(func=_house_demand)

    ww = top.add_parser("wastewater", help="industrial wastewater to sewer").add_subparsers(dest="cmd", required=True)
    p = ww.add_parser("report", help="machining effluent: separator, neutralisation, DAF, sludge, NOM-002 check")
    p.add_argument("file")
    p.add_argument("--strict", action="store_true", help="exit with 1 if a limit is exceeded")
    p.set_defaults(func=_wastewater_report)

    p = top.add_parser("gui", help="open the calculators in the browser")
    p.add_argument("--port", type=int, default=8765)
    p.add_argument("--no-browser", action="store_true", help="only start the server")
    p.set_defaults(func=_gui)

    spray = top.add_parser("spray", help="spray washing and rinsing").add_subparsers(dest="cmd", required=True)
    p = spray.add_parser("station", help="evaluate a wash/rinse station from a TOML file")
    p.add_argument("config")
    p.add_argument("--strict", action="store_true", help="exit with 1 if there are warnings")
    p.set_defaults(func=_spray_station)
    p = spray.add_parser("design", help="choose nozzles, bars, pipes and pump duty from a short brief")
    p.add_argument("config")
    p.add_argument("--station-out", help="also write the chosen layout as a station TOML file")
    p.set_defaults(func=_spray_design)
    p = spray.add_parser("optimize", help="search pipe distance and count for the smallest pump (multi-start)")
    p.add_argument("config")
    p.add_argument("--from", dest="distance_from", type=float, help="nearest pipe distance to try, m (default 0.10)")
    p.add_argument("--to", dest="distance_to", type=float, help="farthest pipe distance to try, m (default 0.80)")
    p.add_argument("--zones", type=int, help="distance zones, each with its own starts and descent (default 4)")
    p.add_argument("--steps", type=int, help="descent steps per zone (default 16)")
    p.add_argument("--seed", type=int, help="random seed; change it to check the result holds")
    p.set_defaults(func=_spray_optimize)
    p = spray.add_parser("compare", help="compare station designs side by side")
    p.add_argument("configs", nargs="+")
    p.set_defaults(func=_spray_compare)
    p = spray.add_parser("impact", help="impact pressure of one nozzle versus distance")
    p.add_argument("spec")
    p.add_argument("--pressure", type=float, required=True, help="bar")
    p.add_argument("--distances", type=float, nargs="+", default=[10, 15, 25, 40, 50], help="cm")
    p.set_defaults(func=_spray_impact)
    p = spray.add_parser("manifold", help="diameter and length of a spray bar")
    p.add_argument("--nozzle", required=True, help='e.g. "hp:40010", "turbo:025:20"')
    p.add_argument("--pressure", type=float, required=True, help="nozzle pressure, bar")
    p.add_argument("--count", type=int, required=True, help="nozzles on the bar")
    p.add_argument("--spacing", type=float, required=True, help="m between nozzles")
    p.add_argument("--feed", choices=["end", "center"], default="end")
    p.add_argument("--schedule", choices=["40", "80"], default="40")
    p.add_argument("--min-size", default='1/2"', help='smallest pipe accepted, e.g. 1/2"')
    p.set_defaults(func=_spray_manifold)

    p = spray.add_parser("nozzle", help="flow and impact of one nozzle")
    p.add_argument("spec", help='e.g. "hp:25030", "turbo:030:20", "iso:04"')
    p.add_argument("--pressure", type=float, required=True, help="bar")
    p.set_defaults(func=_spray_nozzle)

    args = parser.parse_args(argv)
    return args.func(args)


if __name__ == "__main__":
    sys.exit(main())
