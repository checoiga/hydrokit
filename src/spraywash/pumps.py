"""Pump curves and the operating point against a system of nozzles and pipes."""

from __future__ import annotations

import math
from collections.abc import Callable, Sequence
from dataclasses import dataclass

from spraywash.nozzles import Nozzle
from spraywash.pipes import Pipe
from spraywash.units import head_m_to_bar


@dataclass
class PumpCurve:
    """A centrifugal or peripheral pump curve: pressure in bar versus flow in L/min.

    points: (flow_lpm, pressure_bar) pairs with increasing flow and
    non-increasing pressure. Between points the curve is interpolated linearly.
    """

    name: str
    points: Sequence[tuple[float, float]]

    def __post_init__(self) -> None:
        pts = sorted(self.points)
        if len(pts) < 2:
            raise ValueError("A pump curve needs at least two points")
        for (q0, p0), (q1, p1) in zip(pts, pts[1:]):
            if q1 <= q0:
                raise ValueError("Flows in a pump curve must be distinct")
            if p1 > p0:
                raise ValueError("Pressure must not rise with flow in a pump curve")
        self.points = pts

    @classmethod
    def from_head(cls, name: str, points_m: Sequence[tuple[float, float]]) -> "PumpCurve":
        """Build from (flow L/min, head m) pairs, as most curves are published."""
        return cls(name, [(q, head_m_to_bar(h)) for q, h in points_m])

    @property
    def max_flow(self) -> float:
        return self.points[-1][0]

    def pressure(self, flow_lpm: float) -> float:
        pts = self.points
        if flow_lpm <= pts[0][0]:
            return pts[0][1]
        for (q0, p0), (q1, p1) in zip(pts, pts[1:]):
            if q0 <= flow_lpm <= q1:
                return p0 + (p1 - p0) * (flow_lpm - q0) / (q1 - q0)
        return pts[-1][1]


@dataclass
class PositiveDisplacementPump:
    """Plunger (triplex) pump: fixed flow, pressure set by the nozzles up to the
    relief/unloader setting."""

    name: str
    flow_lpm: float
    max_pressure_bar: float


def nozzle_system_pressure(nozzles: Sequence[Nozzle], flow_lpm: float) -> float:
    """Manifold pressure needed to push flow_lpm through nozzles in parallel."""
    k_total = sum(n.k for n in nozzles)
    return (flow_lpm / k_total) ** 2


def system_pressure(
    nozzles: Sequence[Nozzle], pipe: Pipe | None, flow_lpm: float, static_bar: float = 0.0
) -> float:
    """Pump discharge pressure needed for a flow: nozzles + pipe + static lift."""
    p = nozzle_system_pressure(nozzles, flow_lpm) + static_bar
    if pipe is not None:
        p += pipe.loss_bar(flow_lpm)
    return p


@dataclass
class OperatingPoint:
    flow_lpm: float
    pump_pressure_bar: float
    nozzle_pressure_bar: float
    pipe_loss_bar: float


def _bisect(fn: Callable[[float], float], lo: float, hi: float, tol: float = 1e-6) -> float:
    f_lo = fn(lo)
    for _ in range(200):
        mid = (lo + hi) / 2.0
        f_mid = fn(mid)
        if abs(hi - lo) < tol:
            break
        if (f_mid > 0) == (f_lo > 0):
            lo, f_lo = mid, f_mid
        else:
            hi = mid
    return (lo + hi) / 2.0


def operating_point(
    pump: PumpCurve | PositiveDisplacementPump,
    nozzles: Sequence[Nozzle],
    pipe: Pipe | None = None,
    static_bar: float = 0.0,
) -> OperatingPoint:
    """Where the pump curve meets the system curve."""
    if not nozzles:
        raise ValueError("At least one nozzle is required")

    if isinstance(pump, PositiveDisplacementPump):
        q = pump.flow_lpm
        p_needed = system_pressure(nozzles, pipe, q, static_bar)
        if p_needed > pump.max_pressure_bar:
            # The unloader/relief valve opens: nozzles get the pressure the
            # pump can hold and the rest of the flow bypasses.
            p_pump = pump.max_pressure_bar
            q = _bisect(
                lambda x: system_pressure(nozzles, pipe, x, static_bar) - p_pump, 0.0, q
            )
        else:
            p_pump = p_needed
    else:
        def balance(x: float) -> float:
            return pump.pressure(x) - system_pressure(nozzles, pipe, x, static_bar)

        if balance(0.0) <= 0:
            return OperatingPoint(0.0, pump.pressure(0.0), 0.0, 0.0)
        q = _bisect(balance, 0.0, pump.max_flow)
        p_pump = pump.pressure(q)

    loss = pipe.loss_bar(q) if pipe else 0.0
    p_nozzle = max(p_pump - loss - static_bar, 0.0)
    return OperatingPoint(q, p_pump, p_nozzle, loss)


def pressure_drop_fraction(curve: PumpCurve, flow_lpm: float) -> float:
    """Fraction of shut-off pressure lost at this flow (0 = shut-off, 1 = none left)."""
    shutoff = curve.pressure(0.0)
    return 1.0 - curve.pressure(flow_lpm) / shutoff if shutoff > 0 else math.nan
