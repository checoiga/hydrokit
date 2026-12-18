"""Extended-period simulation: a sequence of steady snapshots in which tank
levels move with their net inflow and pumps switch on and off on tank levels.
"""

from __future__ import annotations

import math
from dataclasses import dataclass, field

from hydrokit.demand import Criteria
from hydrokit.network import Network, Pump, Reservoir, Tank
from hydrokit.solver import solve
from hydrokit.units import hydraulic_power_kw


@dataclass
class LevelControl:
    """Switch a pump on when the lowest of ``tanks`` falls to ``on_below``
    (fraction of its working range) and off when even the lowest has risen to
    ``off_above``. Watching the lowest tank keeps wells running while any part
    of the city is short."""

    pump: str
    tanks: tuple[str, ...]
    on_below: float
    off_above: float

    def __post_init__(self) -> None:
        if not 0 <= self.on_below < self.off_above <= 1:
            raise ValueError("Need 0 ≤ on_below < off_above ≤ 1")


@dataclass
class Step:
    hour: float
    demand_lps: float
    pumped_lps: dict[str, float]
    tank_fraction: dict[str, float]
    min_pressure_m: float
    min_pressure_node: str
    max_pressure_m: float
    low_nodes: list[str]
    low_population: float
    power_kw: float
    spill_lps: float
    converged: bool
    tank_inflow_lps: dict[str, float] = field(default_factory=dict)


@dataclass
class Run:
    steps: list[Step] = field(default_factory=list)
    step_h: float = 0.25
    population: float = 0.0
    criteria: Criteria = field(default_factory=Criteria)

    @property
    def energy_kwh(self) -> float:
        return sum(s.power_kw for s in self.steps) * self.step_h

    @property
    def supplied_m3(self) -> float:
        return sum(s.demand_lps for s in self.steps) * self.step_h * 3.6

    @property
    def kwh_per_m3(self) -> float:
        return self.energy_kwh / self.supplied_m3 if self.supplied_m3 else math.nan

    @property
    def spilled_m3(self) -> float:
        return sum(s.spill_lps for s in self.steps) * self.step_h * 3.6

    def worst(self) -> Step:
        return min(self.steps, key=lambda s: s.min_pressure_m)

    def hours_with_low_pressure(self) -> float:
        return sum(self.step_h for s in self.steps if s.low_nodes)

    def guarantee(self) -> float:
        """Share of population-hours served at or above the minimum pressure."""
        if not self.steps or not self.population:
            return math.nan
        lost = sum(s.low_population for s in self.steps)
        return 1.0 - lost / (self.population * len(self.steps))

    def pump_hours(self) -> dict[str, float]:
        out: dict[str, float] = {}
        for s in self.steps:
            for pid, q in s.pumped_lps.items():
                out[pid] = out.get(pid, 0.0) + (self.step_h if q > 1e-6 else 0.0)
        return out

    def produced_m3(self) -> dict[str, float]:
        out: dict[str, float] = {}
        for s in self.steps:
            for pid, q in s.pumped_lps.items():
                out[pid] = out.get(pid, 0.0) + q * self.step_h * 3.6
        return out


def _tank_one_way(net: Network, level: dict[str, float]) -> tuple[dict[str, int], set[str]]:
    one_way: dict[str, int] = {}
    closed: set[str] = set()
    for t in net.tanks():
        lv = level[t.id]
        if lv <= t.level_min_m + 1e-6:
            into = 1          # may only fill
        elif lv >= t.level_max_m - 1e-6:
            into = -1         # may only drain
        else:
            continue
        for lk in net.links.values():
            if lk.end == t.id:
                sign = into
            elif lk.start == t.id:
                sign = -into
            else:
                continue
            if isinstance(lk, Pump) and sign < 0:
                closed.add(lk.id)
            else:
                one_way[lk.id] = sign
    return one_way, closed


def run(net: Network, criteria: Criteria, hours: float = 24.0, step_h: float = 0.25,
        controls: list[LevelControl] | None = None, demand_multiplier: float = 1.0,
        start_hour: float = 0.0) -> Run:
    """Simulate ``hours`` from ``start_hour``. Junction demands are their
    average ``demand_lps`` × multiplier × the hourly pattern."""
    controls = controls or []
    level = {t.id: t.level_init_m for t in net.tanks()}
    pumps = {p.id: p for p in net.pumps()}
    state = {c.pump: pumps[c.pump].on for c in controls}
    population = sum(j.population for j in net.junctions())
    result = Run(step_h=step_h, population=population, criteria=criteria)
    flows = None
    nsteps = int(round(hours / step_h))
    for k in range(nsteps):
        hour = start_hour + k * step_h
        for c in controls:
            frac = min((level[t] - net.nodes[t].level_min_m) / (net.nodes[t].level_max_m - net.nodes[t].level_min_m)
                       for t in c.tanks)
            if frac <= c.on_below:
                state[c.pump] = True
            elif frac >= c.off_above:
                state[c.pump] = False
        saved = {pid: p.on for pid, p in pumps.items()}
        for pid, on in state.items():
            pumps[pid].on = on
        f = criteria.factor(hour + step_h / 2) * demand_multiplier
        demands = {j.id: j.demand_lps * f for j in net.junctions()}
        fixed = {}
        for n in net.nodes.values():
            if isinstance(n, Reservoir):
                fixed[n.id] = n.head
            elif isinstance(n, Tank):
                fixed[n.id] = n.elevation + level[n.id]
        one_way, closed = _tank_one_way(net, level)
        snap = solve(net, demands, fixed, extra_closed=closed, one_way=one_way, start_flows=flows)
        flows = snap.flows
        for pid, on in saved.items():
            pumps[pid].on = on

        spill = 0.0
        inflow = {}
        for t in net.tanks():
            net_in = t.supply_lps
            for lk in net.links.values():
                if lk.end == t.id:
                    net_in += snap.flows[lk.id]
                elif lk.start == t.id:
                    net_in -= snap.flows[lk.id]
            inflow[t.id] = net_in
            new = level[t.id] + net_in / 1000.0 * step_h * 3600.0 / t.area_m2
            if new > t.level_max_m:
                spill += (new - t.level_max_m) * t.area_m2 / (step_h * 3.6)
                new = t.level_max_m
            level[t.id] = max(new, t.level_min_m)

        power = 0.0
        pumped = {}
        for p in pumps.values():
            q = snap.flows[p.id] if p.id not in snap.closed else 0.0
            pumped[p.id] = max(q, 0.0)
            if q > 1e-6:
                power += hydraulic_power_kw(q, p.head_gain(q)) / p.efficiency(q)
        service = {nid: pr for nid, pr in snap.pressures.items() if net.nodes[nid].service}
        low = [nid for nid, pr in service.items() if pr < criteria.min_pressure_m]
        low += [nid for nid in snap.disconnected if net.nodes[nid].service]
        low_pop = sum(net.nodes[nid].population for nid in low)
        node = min(service, key=service.get) if service else ""
        pmin = service[node] if service else math.nan
        if any(net.nodes[nid].service for nid in snap.disconnected):
            pmin = -math.inf
            node = next(nid for nid in snap.disconnected if net.nodes[nid].service)
        pmax = max(service.values()) if service else math.nan
        result.steps.append(Step(
            hour=hour, demand_lps=sum(demands.values()), pumped_lps=pumped,
            tank_fraction={t.id: (level[t.id] - t.level_min_m) / (t.level_max_m - t.level_min_m)
                           for t in net.tanks()},
            min_pressure_m=pmin, min_pressure_node=node, max_pressure_m=pmax,
            low_nodes=low, low_population=low_pop, power_kw=power, spill_lps=spill,
            converged=snap.converged, tank_inflow_lps=inflow))
    return result

