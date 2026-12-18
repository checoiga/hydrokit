"""The water network: nodes (junctions, reservoirs, tanks) and links (pipes,
pumps, aquifer drawdown).

Units: elevations and heads in metres, flows in L/s, pipe diameters in mm,
lengths in m. A link carries positive flow from ``start`` to ``end``.
"""

from __future__ import annotations

import math
from collections import defaultdict, deque
from dataclasses import dataclass, field

from hydrokit.hydraulics.pumps import PumpCurve


@dataclass
class Junction:
    id: str
    x: float
    y: float
    elevation: float
    demand_lps: float = 0.0   # average consumption served here
    population: float = 0.0
    service: bool = True      # False for internal nodes (inside a well, a station)


@dataclass
class Reservoir:
    """A fixed water level: an aquifer's static level, a dam."""

    id: str
    x: float
    y: float
    head: float


@dataclass
class Tank:
    """A storage tank, elevated or on the ground. Its water level moves with
    the net inflow. ``supply_lps`` is water fed from outside the network
    (a treatment plant filling its clear-water tank)."""

    id: str
    x: float
    y: float
    elevation: float          # bottom of the water
    diameter_m: float
    level_init_m: float
    level_min_m: float
    level_max_m: float
    supply_lps: float = 0.0

    def __post_init__(self) -> None:
        if not 0 <= self.level_min_m <= self.level_init_m <= self.level_max_m:
            raise ValueError(f"Tank {self.id}: levels must satisfy min ≤ initial ≤ max")
        if self.diameter_m <= 0:
            raise ValueError(f"Tank {self.id}: diameter must be positive")

    @property
    def area_m2(self) -> float:
        return math.pi * self.diameter_m**2 / 4.0

    @property
    def capacity_m3(self) -> float:
        return self.area_m2 * (self.level_max_m - self.level_min_m)


@dataclass
class Pipe:
    id: str
    start: str
    end: str
    length_m: float
    diameter_mm: float
    roughness_c: float = 130.0   # Hazen-Williams C
    closed: bool = False
    check_valve: bool = False    # flow only from start to end

    def resistance(self) -> float:
        """r in h = r·Q·|Q|^0.852 with Q in m³/s (Hazen-Williams)."""
        d = self.diameter_mm / 1000.0
        return 10.67 * self.length_m / (self.roughness_c**1.852 * d**4.87)

    def headloss(self, flow_lps: float) -> float:
        q = flow_lps / 1000.0
        return self.resistance() * q * abs(q) ** 0.852

    def velocity(self, flow_lps: float) -> float:
        return abs(flow_lps) / 1000.0 / (math.pi * (self.diameter_mm / 1000.0) ** 2 / 4.0)


@dataclass
class Pump:
    """A pump (or a station of identical pumps in parallel). Head is added from
    start to end; a pump never runs backwards (built-in check valve)."""

    id: str
    start: str
    end: str
    curve: PumpCurve
    count: int = 1          # identical pumps in parallel, all running when on
    on: bool = True
    speed: float = 1.0

    def head_gain(self, flow_lps: float) -> float:
        h0, r = self.curve.quadratic()
        q_each = flow_lps / self.count
        return self.speed**2 * h0 - r * q_each * q_each

    def efficiency(self, flow_lps: float) -> float:
        return self.curve.efficiency(flow_lps / self.count / max(self.speed, 1e-6))


@dataclass
class Drawdown:
    """Aquifer response of a well: the water level in the well falls linearly
    with the pumped flow, s = Q / specific capacity."""

    id: str
    start: str
    end: str
    specific_capacity_lps_per_m: float
    closed: bool = False

    def headloss(self, flow_lps: float) -> float:
        return flow_lps / self.specific_capacity_lps_per_m


Node = Junction | Reservoir | Tank
Link = Pipe | Pump | Drawdown


@dataclass
class Network:
    nodes: dict[str, Node] = field(default_factory=dict)
    links: dict[str, Link] = field(default_factory=dict)

    def add(self, item: Node | Link) -> Node | Link:
        if isinstance(item, (Junction, Reservoir, Tank)):
            if item.id in self.nodes:
                raise ValueError(f"Duplicate node {item.id}")
            self.nodes[item.id] = item
        else:
            if item.id in self.links:
                raise ValueError(f"Duplicate link {item.id}")
            for end in (item.start, item.end):
                if end not in self.nodes:
                    raise ValueError(f"Link {item.id}: unknown node {end}")
            if item.start == item.end:
                raise ValueError(f"Link {item.id} starts and ends at the same node")
            self.links[item.id] = item
        return item

    def junctions(self) -> list[Junction]:
        return [n for n in self.nodes.values() if isinstance(n, Junction)]

    def tanks(self) -> list[Tank]:
        return [n for n in self.nodes.values() if isinstance(n, Tank)]

    def reservoirs(self) -> list[Reservoir]:
        return [n for n in self.nodes.values() if isinstance(n, Reservoir)]

    def pipes(self) -> list[Pipe]:
        return [lk for lk in self.links.values() if isinstance(lk, Pipe)]

    def pumps(self) -> list[Pump]:
        return [lk for lk in self.links.values() if isinstance(lk, Pump)]

    def adjacency(self) -> dict[str, list[tuple[str, str]]]:
        adj: dict[str, list[tuple[str, str]]] = defaultdict(list)
        for lk in self.links.values():
            adj[lk.start].append((lk.id, lk.end))
            adj[lk.end].append((lk.id, lk.start))
        return adj

    def unreachable(self) -> list[str]:
        """Junctions with no path (any link, open or not) to a reservoir or tank."""
        adj = self.adjacency()
        seen = {n.id for n in self.nodes.values() if not isinstance(n, Junction)}
        todo = deque(seen)
        while todo:
            n = todo.popleft()
            for _, other in adj[n]:
                if other not in seen:
                    seen.add(other)
                    todo.append(other)
        return sorted(j.id for j in self.junctions() if j.id not in seen)

    def total_demand_lps(self) -> float:
        return sum(j.demand_lps for j in self.junctions())

    def pipe_length_km(self) -> float:
        return sum(p.length_m for p in self.pipes()) / 1000.0
