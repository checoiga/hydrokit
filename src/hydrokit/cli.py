"""Command line: hydrokit design | simulate | pumps."""

from __future__ import annotations

import argparse
import sys

from hydrokit import __version__
from hydrokit.catalogs import altamira_tx, kor, trust
from hydrokit.city import CitySpec, generate
from hydrokit.demand import Criteria
from hydrokit.report import design_lines, simulation_lines, treatment_lines
from hydrokit.simulate import run


def _city_args(p: argparse.ArgumentParser) -> None:
    p.add_argument("--population", type=int, default=50_000)
    p.add_argument("--seed", type=int, default=1)
    p.add_argument("--density", type=float, default=8000.0, help="people per km²")
    p.add_argument("--block", type=float, default=200.0, help="street block in m")
    p.add_argument("--well-share", type=float, default=0.6, help="share of max-day water from wells")
    p.add_argument("--per-capita", type=float, default=200.0, help="L/person/day used")
    p.add_argument("--losses", type=float, default=0.25, help="share of production lost to leaks")
    p.add_argument("--min-pressure", type=float, default=15.0)
    p.add_argument("--max-pressure", type=float, default=50.0)


def _spec(a) -> CitySpec:
    cr = Criteria(per_capita_lpd=a.per_capita, loss_fraction=a.losses,
                  min_pressure_m=a.min_pressure, max_pressure_m=a.max_pressure)
    return CitySpec(population=a.population, seed=a.seed, density_per_km2=a.density, block_m=a.block,
                    well_share=a.well_share, criteria=cr)


def _out(lines: list[str], path: str | None) -> None:
    text = "\n".join(lines) + "\n"
    if path:
        with open(path, "w", encoding="utf-8") as fh:
            fh.write(text)
        print(f"Report written to {path}")
    else:
        sys.stdout.write(text)


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(prog="hydrokit", description="Water supply of a city: wells, dam, tanks, "
                                 "pipes, pumps and treatment, simulated hour by hour.")
    ap.add_argument("--version", action="version", version=f"hydrokit {__version__}")
    sub = ap.add_subparsers(dest="cmd", required=True)
    d = sub.add_parser("design", help="generate a city and size its water system")
    _city_args(d)
    d.add_argument("--out")
    s = sub.add_parser("simulate", help="design, then simulate days of operation")
    _city_args(s)
    s.add_argument("--hours", type=float, default=48.0)
    s.add_argument("--step", type=float, default=0.25, help="hydraulic step in hours")
    s.add_argument("--day", choices=("max", "average"), default="max")
    s.add_argument("--every", type=float, default=2.0, help="table rows every this many hours")
    s.add_argument("--out")
    pp = sub.add_parser("pumps", help="catalogue pumps for a duty")
    pp.add_argument("--flow", type=float, required=True, help="L/s")
    pp.add_argument("--head", type=float, required=True, help="m")
    pp.add_argument("--kind", choices=("well", "booster"), default="well")
    a = ap.parse_args(argv)
    try:
        if a.cmd == "pumps":
            return _pumps(a)
        city = generate(_spec(a))
        lines = design_lines(city)
        if a.cmd == "simulate":
            mult = city.criteria.max_day_factor if a.day == "max" else 1.0
            r = run(city.net, city.criteria, a.hours, a.step, city.controls, demand_multiplier=mult)
            lines += simulation_lines(city, r, a.every) + treatment_lines(city, r)
        _out(lines, a.out)
        return 0
    except ValueError as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 2


def _pumps(a) -> int:
    if a.flow <= 0 or a.head <= 0:
        raise ValueError("flow and head must be positive")
    if a.kind == "well":
        found = sorted(kor.select(a.flow * 60, a.head, count=1000), key=lambda m: kor.shaft_kw(m, a.flow * 60))[:5]
        print(f"Submersible pumps (KOR) for {a.flow:g} L/s at {a.head:g} m:")
        for m in found:
            motor = trust.for_pump(m.hp, 460, m.diameter_in)
            print(f"  {m.code:22s} {m.hp:>5g} HP  {m.diameter_in}\"  head {m.head_m(a.flow * 60):6.1f} m  "
                  f"eff {100 * m.efficiency_at(a.flow * 60):.0f} %  shaft {kor.shaft_kw(m, a.flow * 60):.0f} kW  "
                  f"motor: {motor.name if motor else 'ask the supplier'}")
    else:
        found = altamira_tx.select(a.flow * 60, a.head)
        print(f"Vertical multistage pumps (TX) for {a.flow:g} L/s at {a.head:g} m:")
        for m in found:
            print(f"  {m.code:22s} {m.hp:>5g} HP  head {m.head_m(a.flow * 60):6.1f} m  "
                  f"eff {100 * m.efficiency_at(a.flow * 60):.0f} %")
    if not found:
        print("  none: split the flow over several pumps in parallel")
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
