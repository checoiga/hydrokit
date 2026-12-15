"""Command-line interface.

    spraywash station examples/crate_rinse_plunger.toml
    spraywash nozzle hp:25030 --pressure 100
    spraywash impact turbo:030:20 --pressure 15 --distances 10 25 50
    spraywash compare examples/*.toml
"""

from __future__ import annotations

import argparse
import sys

from spraywash import impact, nozzles, station


def _cmd_station(args: argparse.Namespace) -> int:
    result = station.evaluate(station.load(args.config))
    print(station.report(result))
    return 1 if args.strict and result.warnings else 0


def _cmd_compare(args: argparse.Namespace) -> int:
    results = [station.evaluate(station.load(path)) for path in args.configs]
    print(station.comparison_table(results))
    return 0


def _cmd_impact(args: argparse.Namespace) -> int:
    n = nozzles.parse(args.spec)
    print(f"{n.name} at {args.pressure:g} bar")
    print("| distance cm | peak impact bar | mean impact bar |")
    print("|---|---|---|")
    for d, peak, mean in impact.impact_profile(n, args.pressure, [x / 100 for x in args.distances]):
        print(f"| {d * 100:.0f} | {peak:.3f} | {mean:.4f} |")
    return 0


def _cmd_nozzle(args: argparse.Namespace) -> int:
    n = nozzles.parse(args.spec)
    q = n.flow(args.pressure)
    print(f"{n.name}: K = {n.k:.3f} L/min/√bar")
    print(f"At {args.pressure:g} bar: {q:.2f} L/min, "
          f"jet {nozzles.jet_velocity(args.pressure):.0f} m/s, "
          f"impact {nozzles.impact_force(q, args.pressure):.1f} N")
    if n.max_pressure_bar and args.pressure > n.max_pressure_bar:
        print(f"Warning: above the {n.max_pressure_bar:.0f} bar rating")
    return 0


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="spraywash", description=__doc__,
                                     formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = parser.add_subparsers(dest="command", required=True)

    p_st = sub.add_parser("station", help="evaluate a wash/rinse station from a TOML file")
    p_st.add_argument("config")
    p_st.add_argument("--strict", action="store_true", help="exit with 1 if there are warnings")
    p_st.set_defaults(func=_cmd_station)

    p_cmp = sub.add_parser("compare", help="compare several station designs side by side")
    p_cmp.add_argument("configs", nargs="+")
    p_cmp.set_defaults(func=_cmd_compare)

    p_im = sub.add_parser("impact", help="impact pressure of one nozzle versus distance")
    p_im.add_argument("spec")
    p_im.add_argument("--pressure", type=float, required=True, help="bar")
    p_im.add_argument("--distances", type=float, nargs="+", default=[10, 15, 25, 40, 50], help="cm")
    p_im.set_defaults(func=_cmd_impact)

    p_nz = sub.add_parser("nozzle", help="flow and impact of one nozzle")
    p_nz.add_argument("spec", help='e.g. "hp:25030", "iso:04", "orifice:1.2:40"')
    p_nz.add_argument("--pressure", type=float, required=True, help="bar")
    p_nz.set_defaults(func=_cmd_nozzle)

    args = parser.parse_args(argv)
    return args.func(args)


if __name__ == "__main__":
    sys.exit(main())
