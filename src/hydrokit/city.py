"""A made-up city and its water system, generated from a seed.

The city is a square street grid whose size follows the population and the
density. Ground rises along a random direction and over a random hill;
people live denser towards the centre. Water comes from

* wells around the edge: aquifer → drawdown → submersible pump (chosen from
  the KOR catalogue for the duty) → column and connection pipe → street;
* a dam whose water a treatment plant cleans and stores in a clear-water
  tank outside the city, above it, feeding the grid by gravity through a
  transmission main;
* elevated tanks on the high ground that hold the regulation and reserve
  volume and set the pressure.

Pipes start from a flow tree and are then upsized, the steepest headloss
first, until the peak hour meets the minimum pressure everywhere.
"""

from __future__ import annotations

import heapq
import math
import random
from collections import defaultdict, deque
from dataclasses import dataclass, field

from hydrokit.catalogs import kor, trust
from hydrokit.demand import Criteria
from hydrokit.network import Drawdown, Junction, Network, Pipe, Pump, Reservoir, Tank
from hydrokit.simulate import LevelControl, run
from hydrokit.solver import solve

DIAMETERS_MM = (100, 150, 200, 250, 300, 350, 400, 450, 500, 600, 750, 900, 1050, 1200, 1500)
TANK_WORKING_DEPTH_M = 6.0
TANK_MIN_LEVEL_M = 0.5


@dataclass
class CitySpec:
    population: int = 50_000
    seed: int = 1
    density_per_km2: float = 8000.0
    block_m: float = 200.0
    well_share: float = 0.6          # share of max-day production from wells
    max_well_lps: float = 45.0
    plant_buffer_h: float = 4.0      # clear-water tank, hours of plant production
    removed_streets: float = 0.06    # dead ends and missing blocks
    criteria: Criteria = field(default_factory=Criteria)

    def __post_init__(self) -> None:
        if self.population < 1000:
            raise ValueError("Population below 1000 is not a city")
        if not 0 <= self.well_share <= 1:
            raise ValueError("well_share must be in [0, 1]")
        if self.block_m < 50 or self.density_per_km2 <= 0:
            raise ValueError("block_m ≥ 50 and a positive density")


@dataclass
class WellInfo:
    id: str
    junction: str
    ground_m: float
    static_depth_m: float
    specific_capacity: float
    duty_lps: float
    duty_head_m: float
    pump: str
    hp: float
    motor: str


@dataclass
class City:
    spec: CitySpec
    net: Network
    controls: list[LevelControl]
    wells: list[WellInfo]
    tanks: list[str]
    plant_tank: str | None
    plant_lps: float
    transmission: str | None
    dam_storage_m3: float
    side_m: float
    design_rounds: int
    design_min_pressure_m: float
    notes: list[str] = field(default_factory=list)

    @property
    def criteria(self) -> Criteria:
        return self.spec.criteria


def _smallest(flow_lps: float, v_max: float) -> int:
    for d in DIAMETERS_MM:
        if flow_lps / 1000.0 <= v_max * math.pi * (d / 1000.0) ** 2 / 4.0:
            return d
    return DIAMETERS_MM[-1]


def _connected(nodes: list[str], edges: dict[str, tuple[str, str]]) -> bool:
    adj = defaultdict(list)
    for a, b in edges.values():
        adj[a].append(b)
        adj[b].append(a)
    seen = {nodes[0]}
    todo = deque(seen)
    while todo:
        n = todo.popleft()
        for m in adj[n]:
            if m not in seen:
                seen.add(m)
                todo.append(m)
    return len(seen) == len(nodes)


def _spread(cands: list[str], pos: dict[str, tuple[float, float]], k: int, min_dist: float,
            rng: random.Random | None = None) -> list[str]:
    """Pick k nodes from cands (in their order, or shuffled) at least min_dist apart."""
    order = cands[:]
    if rng is not None:
        rng.shuffle(order)
    chosen: list[str] = []
    dist = min_dist
    while len(chosen) < k and dist > 1:
        for cand in order:
            if cand in chosen:
                continue
            if all(math.dist(pos[cand], pos[o]) >= dist for o in chosen):
                chosen.append(cand)
                if len(chosen) == k:
                    break
        dist *= 0.8
    return chosen


def generate(spec: CitySpec | None = None) -> City:
    spec = spec or CitySpec()
    cr = spec.criteria
    rng = random.Random(spec.seed)
    net = Network()
    notes: list[str] = []

    # ---- ground and people -------------------------------------------------
    side = math.sqrt(spec.population / spec.density_per_km2) * 1000.0
    n = max(3, round(side / spec.block_m) + 1)
    step = side / (n - 1)
    theta = rng.uniform(0, 2 * math.pi)
    slope = rng.uniform(4.0, 10.0) / 1000.0
    hx, hy = rng.uniform(0.2, 0.8) * side, rng.uniform(0.2, 0.8) * side
    hill = rng.uniform(15.0, 30.0)
    cx, cy = side / 2 + rng.uniform(-0.1, 0.1) * side, side / 2 + rng.uniform(-0.1, 0.1) * side

    def ground(x: float, y: float) -> float:
        d2 = (x - hx) ** 2 + (y - hy) ** 2
        return (100.0 + slope * (x * math.cos(theta) + y * math.sin(theta))
                + hill * math.exp(-d2 / (2 * (0.22 * side) ** 2))
                + 1.5 * math.sin(x / 700.0) + 1.5 * math.cos(y / 900.0))

    pos: dict[str, tuple[float, float]] = {}
    weight: dict[str, float] = {}
    for i in range(n):
        for j in range(n):
            nid = f"J{i}_{j}"
            x, y = i * step, j * step
            pos[nid] = (x, y)
            r2 = (x - cx) ** 2 + (y - cy) ** 2
            weight[nid] = 0.35 + math.exp(-r2 / (2 * (0.35 * side) ** 2))
    wsum = sum(weight.values())
    q_avg = cr.average_lps(spec.population)
    for nid, (x, y) in pos.items():
        share = weight[nid] / wsum
        net.add(Junction(nid, x, y, round(ground(x, y), 2), q_avg * share, spec.population * share))
    grid = list(pos)

    # ---- streets ------------------------------------------------------------
    streets: dict[str, tuple[str, str]] = {}
    for i in range(n):
        for j in range(n):
            if i + 1 < n:
                streets[f"S{i}_{j}h"] = (f"J{i}_{j}", f"J{i + 1}_{j}")
            if j + 1 < n:
                streets[f"S{i}_{j}v"] = (f"J{i}_{j}", f"J{i}_{j + 1}")
    degree = defaultdict(int)
    for a, b in streets.values():
        degree[a] += 1
        degree[b] += 1
    for sid in rng.sample(sorted(streets), int(spec.removed_streets * len(streets))):
        a, b = streets[sid]
        if degree[a] <= 2 or degree[b] <= 2:
            continue
        pair = streets.pop(sid)
        if _connected(grid, streets):
            degree[a] -= 1
            degree[b] -= 1
        else:
            streets[sid] = pair

    q_md = cr.max_day_lps(spec.population)
    q_peak = q_md * cr.peak_factor
    elev = {nid: net.nodes[nid].elevation for nid in grid}
    max_elev = max(elev.values())

    # ---- elevated tanks -----------------------------------------------------
    n_tanks = max(1, round(spec.population / 25_000))
    high = sorted(grid, key=lambda nid: -elev[nid])[: max(n_tanks * 4, len(grid) // 4)]
    tank_nodes = _spread(high, pos, n_tanks, side / 2.5)
    v_store = (cr.regulation_fraction() * q_md * 86.4 + cr.reserve_hours * q_md * 3.6)
    base = round(max_elev + cr.min_pressure_m + 5.0, 1)
    tanks = []
    for k, nid in enumerate(tank_nodes, 1):
        v = v_store / len(tank_nodes)
        diam = math.sqrt(4 * v / (math.pi * TANK_WORKING_DEPTH_M))
        tid = f"T{k}"
        x, y = pos[nid]
        net.add(Tank(tid, x + 30, y + 30, base, round(diam, 2),
                     TANK_MIN_LEVEL_M + 0.6 * TANK_WORKING_DEPTH_M, TANK_MIN_LEVEL_M,
                     TANK_MIN_LEVEL_M + TANK_WORKING_DEPTH_M))
        net.add(Pipe(f"{tid}_riser", tid, nid, 60.0, _smallest(q_peak / len(tank_nodes), 1.5)))
        tanks.append(tid)
        notes.append(f"Tank {tid}: {v:,.0f} m³, Ø {diam:.1f} m, tower {base - elev[nid]:.1f} m over the ground at {nid}")
    hgl_target = base + TANK_MIN_LEVEL_M + 0.6 * TANK_WORKING_DEPTH_M

    # ---- treatment plant fed by the dam ------------------------------------
    q_plant = q_md * (1.0 - spec.well_share)
    plant_tank = transmission = None
    dam_storage = 0.0
    feeds = list(tank_nodes)
    if q_plant > 0:
        ux, uy = math.cos(theta), math.sin(theta)    # uphill direction
        px, py = side / 2 + ux * (side / 2 + 1500), side / 2 + uy * (side / 2 + 1500)
        boundary = [nid for nid in grid if min(pos[nid][0], pos[nid][1], side - pos[nid][0], side - pos[nid][1]) < 1
                    and math.dist(pos[nid], pos[min(tank_nodes, key=lambda t: math.dist(pos[t], pos[nid]))]) > side / 4]
        entry = min(boundary, key=lambda nid: math.dist(pos[nid], (px, py)))
        v_plant = q_plant * 3.6 * spec.plant_buffer_h
        elev_plant = round(base + TANK_WORKING_DEPTH_M + 12.0, 1)
        diam = math.sqrt(4 * v_plant / (math.pi * 5.0))
        plant_tank = "PLANT"
        net.add(Tank(plant_tank, px, py, elev_plant, round(diam, 2), 3.0, 0.5, 5.5, supply_lps=q_plant))
        length = math.dist((px, py), pos[entry]) * 1.15
        transmission = "MAIN"
        net.add(Pipe(transmission, plant_tank, entry, round(length), _smallest(q_plant * 1.5, 1.0), 120.0))
        feeds.append(entry)
        dam_storage = q_plant * 86.4 * 240        # 240 days of the plant's flow
        notes.append(f"Plant: {q_plant:.0f} L/s from the dam, clear-water tank {v_plant:,.0f} m³ at "
                     f"{elev_plant:.0f} m, main {length / 1000:.1f} km to {entry}")

    # ---- wells --------------------------------------------------------------
    q_wells = q_md * spec.well_share * 1.15          # pumps idle part of the day
    wells: list[WellInfo] = []
    controls: list[LevelControl] = []
    if q_wells > 0:
        n_wells = math.ceil(q_wells / spec.max_well_lps)
        edge = [nid for nid in grid if math.dist(pos[nid], (side / 2, side / 2)) > 0.28 * side
                and nid not in tank_nodes and nid not in feeds]
        sites = _spread(edge, pos, n_wells, side / (math.sqrt(n_wells) + 1), rng)
        q_each = q_wells / len(sites)
        for k, nid in enumerate(sites, 1):
            wid = f"W{k}"
            g = elev[nid]
            static = round(rng.uniform(50.0, 90.0), 1)
            sc = round(rng.uniform(2.5, 5.0), 2)
            draw = q_each / sc
            setting = static + draw + 15.0
            col_d = _smallest(q_each, 2.0)
            length = setting + 150.0
            col = Pipe(f"{wid}_column", f"{wid}_out", nid, round(length, 1), col_d, 120.0)
            head = hgl_target + 5.0 - (g - static) + draw + col.headloss(q_each)
            m = kor.best(q_each * 60.0, head)
            if m is None:
                raise ValueError(f"No KOR pump for {q_each:.1f} L/s at {head:.0f} m: "
                                 "lower max_well_lps or raise well_share")
            curve = m.curve()
            curve.best_efficiency = m.efficiency
            curve.best_flow_lps = m.q_bep_lpm / 60.0
            motor = trust.for_pump(m.hp, 460, m.diameter_in)
            net.add(Reservoir(f"{wid}_aquifer", *pos[nid], g - static))
            net.add(Junction(f"{wid}_intake", *pos[nid], g - setting, service=False))
            net.add(Junction(f"{wid}_out", *pos[nid], g - setting, service=False))
            net.add(Drawdown(f"{wid}_drawdown", f"{wid}_aquifer", f"{wid}_intake", sc))
            net.add(Pump(f"{wid}_pump", f"{wid}_intake", f"{wid}_out", curve))
            net.add(col)
            stage = (k - 1) % 4          # lead pump first, the others lag
            controls.append(LevelControl(f"{wid}_pump", tuple(tanks), 0.7 - 0.1 * stage, 0.98 - 0.02 * stage))
            wells.append(WellInfo(wid, nid, g, static, sc, round(q_each, 1), round(head, 1), m.code, m.hp,
                                  motor.name if motor else "above the TRUST range: ask the supplier"))
            feeds.append(nid)

    # ---- street pipes: tree start, then upsizing ----------------------------
    adj = defaultdict(list)
    for sid, (a, b) in streets.items():
        adj[a].append((sid, b))
        adj[b].append((sid, a))
    dist = {f: 0.0 for f in feeds}
    parent: dict[str, tuple[str, str]] = {}
    heap = [(0.0, f) for f in feeds]
    while heap:
        d, u = heapq.heappop(heap)
        if d > dist.get(u, math.inf):
            continue
        for sid, v in adj[u]:
            nd = d + math.dist(pos[u], pos[v])
            if nd < dist.get(v, math.inf):
                dist[v] = nd
                parent[v] = (sid, u)
                heapq.heappush(heap, (nd, v))
    carried = {nid: net.nodes[nid].demand_lps * cr.max_day_factor * cr.peak_factor for nid in grid}
    tree_flow: dict[str, float] = {}
    for v in sorted(parent, key=lambda nid: -dist[nid]):
        sid, u = parent[v]
        tree_flow[sid] = carried[v]
        carried[u] += carried[v]
    for sid, (a, b) in streets.items():
        length = math.dist(pos[a], pos[b])
        net.add(Pipe(sid, a, b, round(length, 1), max(100, _smallest(tree_flow.get(sid, 0.0), 1.0))))

    rounds, pmin = design_pipes(net, cr, list(streets), tanks, feeds, adj, pos)
    tank_node = {tid: net.links[f"{tid}_riser"].end for tid in tanks}
    balance = 0
    last = math.inf
    for balance in range(1, 16):
        trial = run(net, cr, 48.0, 0.5, controls, demand_multiplier=cr.max_day_factor)
        second = trial.steps[len(trial.steps) // 2:]
        empty_steps = sum(1 for st in second for t in tanks if st.tank_fraction[t] < 0.02)
        spill = sum(st.spill_lps for st in second) * 0.5 * 3.6
        spill_bad = q_plant > 0 and spill > 0.05 * q_plant * 86.4
        score = empty_steps + (spill / (q_plant * 3.6) if q_plant else 0.0)
        if (not empty_steps and not spill_bad) or score > 0.97 * last:
            break
        last = score
        snap = peak_snapshot(net, cr)
        grown = False
        low = [t for t in tanks if min(st.tank_fraction[t] for st in second) < 0.02]
        full = [t for t in tanks if t not in low]
        for t in low:
            targets = {tank_node[f] for f in full} | ({net.links[transmission].end} if transmission else set())
            grown |= _upsize_path(net, _path(adj, pos, tank_node[t], targets), snap.flows)
        if spill_bad:
            entry = net.links[transmission].end
            grown |= _upsize_path(net, _path(adj, pos, entry, set(tank_node.values())), snap.flows)
        if not grown:
            break
    rounds += balance
    snap = peak_snapshot(net, cr)
    pmin = min(pr for nid, pr in snap.pressures.items() if net.nodes[nid].service)
    if pmin < cr.min_pressure_m:
        notes.append(f"Pipe design stopped at {pmin:.1f} m minimum pressure in the peak hour")
    return City(spec, net, controls, wells, tanks, plant_tank, q_plant, transmission, dam_storage,
                side, rounds, pmin, notes)


def _snapshot(net: Network, cr: Criteria, factor: float, tank_fraction: float):
    demands = {j.id: j.demand_lps * cr.max_day_factor * factor for j in net.junctions()}
    fixed = {}
    for nd in net.nodes.values():
        if isinstance(nd, Reservoir):
            fixed[nd.id] = nd.head
        elif isinstance(nd, Tank):
            frac = 0.5 if nd.supply_lps else tank_fraction
            fixed[nd.id] = nd.elevation + nd.level_min_m + frac * (nd.level_max_m - nd.level_min_m)
    return solve(net, demands, fixed)


def peak_snapshot(net: Network, cr: Criteria, tank_fraction: float = 0.3):
    """Peak hour of the max day, elevated tanks at 30 % of their range."""
    return _snapshot(net, cr, cr.peak_factor, tank_fraction)


def night_snapshot(net: Network, cr: Criteria):
    return _snapshot(net, cr, min(cr.pattern), 0.3)


def refill_shortfall(net: Network, cr: Criteria, tanks: list[str], hours: float = 8.0, snap=None) -> dict[str, float]:
    """Night of the max day with the elevated tanks at 30 %: each must take in
    at least the 70 % it lacks within ``hours``. Returns tank → missing L/s."""
    snap = snap or night_snapshot(net, cr)
    out = {}
    for tid in tanks:
        t = net.nodes[tid]
        need = 0.7 * t.capacity_m3 * 1000.0 / (hours * 3600.0)
        got = -snap.flows[f"{tid}_riser"]
        if got < need:
            out[tid] = need - got
    return out


def _path(adj, pos, src: str, targets: set[str]) -> list[str]:
    dist = {src: 0.0}
    parent: dict[str, tuple[str, str]] = {}
    heap = [(0.0, src)]
    while heap:
        d, u = heapq.heappop(heap)
        if u in targets and u != src:
            out = []
            while u != src:
                sid, u = parent[u]
                out.append(sid)
            return out
        if d > dist[u]:
            continue
        for sid, v in adj[u]:
            nd = d + math.dist(pos[u], pos[v])
            if nd < dist.get(v, math.inf):
                dist[v] = nd
                parent[v] = (sid, u)
                heapq.heappush(heap, (nd, v))
    return []


BOTTLENECK_M_PER_KM = 1.5


def _upsize_path(net: Network, path: list[str], flows: dict[str, float]) -> bool:
    """Upsize the pipes of a path that are bottlenecks (steep headloss)."""
    grown = False
    for sid in path:
        p = net.links[sid]
        if abs(p.headloss(flows[sid])) / p.length_m * 1000.0 > BOTTLENECK_M_PER_KM:
            grown |= _upsize(net, sid)
    return grown


def _upsize(net: Network, sid: str) -> bool:
    p = net.links[sid]
    if p.diameter_mm >= DIAMETERS_MM[-1]:
        return False
    p.diameter_mm = DIAMETERS_MM[DIAMETERS_MM.index(p.diameter_mm) + 1]
    return True


def design_pipes(net: Network, cr: Criteria, street_ids: list[str], tanks: list[str] = (),
                 feeds: list[str] = (), adj=None, pos=None, max_rounds: int = 80,
                 share: float = 0.05) -> tuple[int, float]:
    """Upsize street pipes until (1) the peak hour, with the elevated tanks at
    30 % of their range, keeps the minimum pressure everywhere, and (2) every
    elevated tank refills at night (pipes on the path from the nearest other
    source are upsized)."""
    pmin = -math.inf
    tank_node = {tid: net.links[f"{tid}_riser"].end for tid in tanks}
    last_short = math.inf
    for rnd in range(max_rounds + 1):
        snap = peak_snapshot(net, cr)
        service = [pr for nid, pr in snap.pressures.items() if net.nodes[nid].service]
        pmin = min(service) if service else math.nan
        if pmin < cr.min_pressure_m:
            grad = []
            for sid in street_ids:
                p = net.links[sid]
                if p.diameter_mm < DIAMETERS_MM[-1]:
                    grad.append((abs(p.headloss(snap.flows[sid])) / p.length_m, sid))
            if not grad:
                break
            grad.sort(reverse=True)
            for _, sid in grad[: max(1, int(share * len(grad)))]:
                _upsize(net, sid)
            continue
        if not tanks or adj is None:
            return rnd, pmin
        night = night_snapshot(net, cr)
        short = refill_shortfall(net, cr, list(tanks), snap=night)
        total = sum(short.values())
        if not short or total > 0.97 * last_short:
            return rnd, pmin           # met, or pipes are no longer what limits it
        last_short = total
        grown = False
        for tid in short:
            others = {f for f in feeds if f != tank_node[tid]}
            grown |= _upsize_path(net, _path(adj, pos, tank_node[tid], others), night.flows)
        if not grown:
            return rnd, pmin
    return max_rounds, pmin


def pipe_inventory(net: Network) -> dict[int, float]:
    """km of pipe by diameter."""
    out: dict[int, float] = defaultdict(float)
    for p in net.pipes():
        out[int(p.diameter_mm)] += p.length_m / 1000.0
    return dict(sorted(out.items()))
