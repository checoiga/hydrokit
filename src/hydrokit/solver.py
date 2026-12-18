"""Steady-state hydraulics of a looped network: the global gradient method.

Unknowns are the heads at junctions and the flows in links. Reservoirs and
tanks are fixed heads for one snapshot. Each Newton step linearises every
link, h(Q) ≈ h(Q₀) + (Q − Q₀)/p with p = 1/h'(Q₀), and puts the new flows
into node continuity. That leaves one sparse, symmetric, positive-definite
system for the heads,

    Σ p·(Hᵢ − Hⱼ) = Σ (Q₀ − p·h(Q₀)) signed in/out − demandᵢ,

solved here by conjugate gradients with a diagonal preconditioner (pure
Python, no external libraries). Flows then follow link by link. Pumps and
check valves change status between iterations: a pump that would run
backwards closes and reopens when the head across it falls below its
shut-off head.
"""

from __future__ import annotations

import math
from collections import deque
from dataclasses import dataclass, field

from hydrokit.network import Drawdown, Junction, Network, Pipe, Pump

CLOSED_P = 1e-6        # L/s per metre: what a closed link still conducts
MIN_GRADIENT = 1e-5    # m per L/s: floor on h'(Q) near zero flow


@dataclass
class Snapshot:
    heads: dict[str, float]
    flows: dict[str, float]
    closed: set[str]
    disconnected: list[str]
    iterations: int
    converged: bool
    pressures: dict[str, float] = field(default_factory=dict)

    def min_pressure(self) -> tuple[str, float]:
        if not self.pressures:
            return "", math.nan
        nid = min(self.pressures, key=self.pressures.get)
        return nid, self.pressures[nid]


def _link_terms(link, q: float) -> tuple[float, float]:
    """(h(Q), h'(Q)) with h the head drop from start to end."""
    if isinstance(link, Pipe):
        r = link.resistance()
        qm = q / 1000.0
        h = r * qm * abs(qm) ** 0.852
        g = 1.852 * r * abs(qm) ** 0.852 / 1000.0
        return h, max(g, MIN_GRADIENT)
    if isinstance(link, Pump):
        h0, r = link.curve.quadratic()
        c = link.count
        h = -(link.speed**2 * h0 - r * q * abs(q) / (c * c))
        g = 2.0 * r * abs(q) / (c * c)
        return h, max(g, 1e-4)
    if isinstance(link, Drawdown):
        g = 1.0 / link.specific_capacity_lps_per_m
        return q * g, g
    raise TypeError(link)


def _pcg(diag: list[float], off: list[dict[int, float]], b: list[float], x0: list[float],
         tol: float = 1e-10, max_iter: int = 5000) -> list[float]:
    n = len(b)
    x = x0[:]

    def matvec(v: list[float]) -> list[float]:
        out = [diag[i] * v[i] for i in range(n)]
        for i in range(n):
            s = 0.0
            for j, a in off[i].items():
                s += a * v[j]
            out[i] += s
        return out

    ax = matvec(x)
    r = [b[i] - ax[i] for i in range(n)]
    z = [r[i] / diag[i] for i in range(n)]
    p = z[:]
    rz = sum(r[i] * z[i] for i in range(n))
    bnorm = math.sqrt(sum(v * v for v in b)) or 1.0
    for _ in range(max_iter):
        if math.sqrt(sum(v * v for v in r)) <= tol * bnorm:
            break
        ap = matvec(p)
        pap = sum(p[i] * ap[i] for i in range(n))
        if pap <= 0:
            break
        alpha = rz / pap
        for i in range(n):
            x[i] += alpha * p[i]
            r[i] -= alpha * ap[i]
        z = [r[i] / diag[i] for i in range(n)]
        rz_new = sum(r[i] * z[i] for i in range(n))
        beta = rz_new / rz
        rz = rz_new
        p = [z[i] + beta * p[i] for i in range(n)]
    return x


def _initial_flow(link) -> float:
    if isinstance(link, Pump):
        return 0.6 * link.curve.max_flow * link.count * link.speed
    if isinstance(link, Pipe):
        return 1000.0 * 0.3 * math.pi * (link.diameter_mm / 1000.0) ** 2 / 4.0   # 0.3 m/s
    return 1.0


def solve(net: Network, demands: dict[str, float] | None = None,
          fixed_heads: dict[str, float] | None = None,
          extra_closed: set[str] | None = None,
          one_way: dict[str, int] | None = None,
          start_flows: dict[str, float] | None = None,
          accuracy: float = 1e-5, max_iter: int = 150) -> Snapshot:
    """One steady snapshot.

    demands: L/s per junction (default: each junction's demand_lps).
    fixed_heads: head of every reservoir and tank (default: reservoir head,
    tank bottom + initial level).
    extra_closed: links closed for this snapshot.
    one_way: link → +1 or −1, the only flow sign allowed (a tank that is full
    may only give water, an empty one only take it).
    """
    demands = demands if demands is not None else {j.id: j.demand_lps for j in net.junctions()}
    if fixed_heads is None:
        fixed_heads = {}
        for n in net.nodes.values():
            if not isinstance(n, Junction):
                fixed_heads[n.id] = n.head if hasattr(n, "head") else n.elevation + n.level_init_m
    one_way = dict(one_way or {})
    for lk in net.links.values():
        if isinstance(lk, Pump):
            one_way.setdefault(lk.id, 1)
        elif isinstance(lk, Pipe) and lk.check_valve:
            one_way.setdefault(lk.id, 1)

    closed = set(extra_closed or ())
    for lk in net.links.values():
        if getattr(lk, "closed", False) or (isinstance(lk, Pump) and (not lk.on or lk.speed <= 0)):
            closed.add(lk.id)
    forced = set(closed)
    q = {lid: (start_flows or {}).get(lid, _initial_flow(lk)) for lid, lk in net.links.items()}
    for lid in closed:
        q[lid] = 0.0

    junctions = [j.id for j in net.junctions()]
    heads: dict[str, float] = dict(fixed_heads)
    converged = False
    it = 0
    flips = 0
    disconnected: list[str] = []
    for it in range(1, max_iter + 1):
        # junctions cut off from every fixed head by closed links
        adj: dict[str, list[str]] = {n: [] for n in net.nodes}
        for lid, lk in net.links.items():
            if lid not in closed:
                adj[lk.start].append(lk.end)
                adj[lk.end].append(lk.start)
        seen = set(fixed_heads)
        todo = deque(seen)
        while todo:
            n = todo.popleft()
            for m in adj[n]:
                if m not in seen:
                    seen.add(m)
                    todo.append(m)
        active = [j for j in junctions if j in seen]
        disconnected = [j for j in junctions if j not in seen]
        index = {j: i for i, j in enumerate(active)}
        n = len(active)
        diag = [0.0] * n
        off: list[dict[int, float]] = [dict() for _ in range(n)]
        rhs = [-demands.get(j, 0.0) for j in active]
        terms = {}
        for lid, lk in net.links.items():
            a, b = lk.start, lk.end
            if lid in closed:
                p, y = CLOSED_P, q[lid]
            else:
                h, g = _link_terms(lk, q[lid])
                p = 1.0 / g
                y = p * h
            terms[lid] = (p, y)
            ia, ib = index.get(a), index.get(b)
            base = q[lid] - y         # flow at zero head difference
            if ia is not None:
                diag[ia] += p
                rhs[ia] -= base
            if ib is not None:
                diag[ib] += p
                rhs[ib] += base
            if ia is not None and ib is not None:
                off[ia][ib] = off[ia].get(ib, 0.0) - p
                off[ib][ia] = off[ib].get(ia, 0.0) - p
            elif ia is not None and b in fixed_heads:
                rhs[ia] += p * fixed_heads[b]
            elif ib is not None and a in fixed_heads:
                rhs[ib] += p * fixed_heads[a]
        x0 = [heads.get(j, 0.0) for j in active]
        if n:
            x = _pcg(diag, off, rhs, x0)
            for j, i in index.items():
                heads[j] = x[i]
        for j in disconnected:
            heads[j] = math.nan

        dq_sum = q_sum = 0.0
        for lid, lk in net.links.items():
            p, y = terms[lid]
            ha, hb = heads.get(lk.start, math.nan), heads.get(lk.end, math.nan)
            if math.isnan(ha) or math.isnan(hb):
                new = 0.0
            else:
                new = q[lid] - y + p * (ha - hb)
            if lid in closed:
                new = 0.0
            dq_sum += abs(new - q[lid])
            q_sum += abs(new)
            q[lid] = new

        # status changes: one-way links
        changed = False
        if flips < 40:
            for lid, sign in one_way.items():
                if lid in forced:
                    continue
                lk = net.links[lid]
                ha, hb = heads.get(lk.start, math.nan), heads.get(lk.end, math.nan)
                if math.isnan(ha) or math.isnan(hb):
                    continue
                if lid not in closed and q[lid] * sign < -1e-9:
                    closed.add(lid)
                    q[lid] = 0.0
                    changed = True
                elif lid in closed:
                    if isinstance(lk, Pump):
                        reopen = (hb - ha) < lk.speed**2 * lk.curve.shutoff_head - 1e-6
                    else:
                        reopen = (ha - hb) * sign > 1e-6
                    if reopen:
                        closed.discard(lid)
                        q[lid] = sign * 0.1
                        changed = True
            if changed:
                flips += 1
        if not changed and q_sum > 0 and dq_sum / q_sum < accuracy:
            converged = True
            break
        if not changed and q_sum == 0:
            converged = True
            break

    snap = Snapshot(heads, q, closed, disconnected, it, converged)
    for j in net.junctions():
        if j.id not in disconnected:
            snap.pressures[j.id] = heads[j.id] - j.elevation
    return snap
