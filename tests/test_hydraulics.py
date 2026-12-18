import math

import pytest

from hydrokit.hydraulics.pumps import PumpCurve, affinity, in_parallel, in_series, npsh_available_m
from hydrokit.network import Drawdown, Junction, Network, Pipe, Pump, Reservoir
from hydrokit.solver import solve


def two_loops() -> Network:
    net = Network()
    net.add(Reservoir("R", 0, 0, 100.0))
    for i, (e, d) in enumerate([(50, 10), (48, 15), (52, 20), (50, 5)]):
        net.add(Junction(f"J{i}", i, 0, e, d))
    net.add(Pipe("P0", "R", "J0", 1000, 300))
    for k, (a, b) in enumerate([("J0", "J1"), ("J0", "J2"), ("J1", "J3"), ("J2", "J3")]):
        net.add(Pipe(f"L{k}", a, b, 800, 200))
    return net


def test_continuity_and_energy_hold_in_a_looped_network():
    net = two_loops()
    snap = solve(net)
    assert snap.converged
    for j in net.junctions():
        inflow = sum(snap.flows[lk.id] for lk in net.links.values() if lk.end == j.id)
        outflow = sum(snap.flows[lk.id] for lk in net.links.values() if lk.start == j.id)
        assert inflow - outflow == pytest.approx(j.demand_lps, abs=1e-6)
    for p in net.pipes():
        drop = snap.heads[p.start] - snap.heads[p.end]
        assert drop == pytest.approx(p.headloss(snap.flows[p.id]), abs=1e-4)


def test_gravity_pipe_matches_hazen_williams_by_hand():
    net = Network()
    net.add(Reservoir("A", 0, 0, 120.0))
    net.add(Reservoir("B", 0, 0, 100.0))
    net.add(Pipe("P", "A", "B", 2000, 250, 130))
    q = solve(net).flows["P"] / 1000.0
    d = 0.25
    expected = (20.0 * 130**1.852 * d**4.87 / (10.67 * 2000)) ** (1 / 1.852)
    assert q == pytest.approx(expected, rel=1e-4)


def test_pump_runs_where_its_curve_meets_the_system():
    net = Network()
    net.add(Reservoir("A", 0, 0, 0.0))
    net.add(Junction("B", 0, 0, 0.0))
    net.add(Reservoir("C", 0, 0, 30.0))
    curve = PumpCurve("p", [(0, 50), (10, 45), (20, 30), (30, 5)])
    net.add(Pump("PU", "A", "B", curve))
    net.add(Pipe("PP", "B", "C", 500, 150))
    snap = solve(net)
    q = snap.flows["PU"]
    assert q > 0
    assert net.links["PU"].head_gain(q) == pytest.approx(30.0 + net.links["PP"].headloss(q), abs=1e-3)


def test_pump_against_a_head_above_shutoff_delivers_nothing():
    net = Network()
    net.add(Reservoir("A", 0, 0, 0.0))
    net.add(Junction("B", 0, 0, 0.0))
    net.add(Reservoir("C", 0, 0, 80.0))
    net.add(Pump("PU", "A", "B", PumpCurve("p", [(0, 50), (30, 5)])))
    net.add(Pipe("PP", "B", "C", 500, 150))
    snap = solve(net)
    assert "PU" in snap.closed
    assert snap.flows["PU"] == 0.0


def test_check_valve_stops_reverse_flow():
    net = Network()
    net.add(Reservoir("A", 0, 0, 50.0))
    net.add(Reservoir("B", 0, 0, 60.0))
    net.add(Pipe("P", "A", "B", 100, 100, check_valve=True))
    snap = solve(net)
    assert snap.flows["P"] == 0.0 and "P" in snap.closed


def test_well_drawdown_is_linear_in_flow():
    net = Network()
    net.add(Reservoir("aq", 0, 0, 50.0))
    net.add(Junction("w", 0, 0, 0.0, 20.0))
    net.add(Drawdown("d", "aq", "w", 4.0))
    snap = solve(net)
    assert snap.heads["w"] == pytest.approx(50.0 - 20.0 / 4.0)


def test_junction_cut_off_by_closed_links_is_reported():
    net = two_loops()
    net.add(Junction("lonely", 0, 0, 40.0, 1.0))
    net.add(Pipe("cut", "J3", "lonely", 100, 100, closed=True))
    snap = solve(net)
    assert snap.disconnected == ["lonely"]
    assert math.isnan(snap.heads["lonely"])
    assert snap.converged


def test_network_rejects_bad_links():
    net = Network()
    net.add(Reservoir("R", 0, 0, 1.0))
    with pytest.raises(ValueError):
        net.add(Pipe("P", "R", "nowhere", 1, 100))
    with pytest.raises(ValueError):
        net.add(Reservoir("R", 0, 0, 1.0))


def test_pump_curve_tools():
    c = PumpCurve("p", [(0, 60), (10, 55), (20, 40), (30, 15)], 0.8, 18)
    h0, r = c.quadratic()
    assert h0 == pytest.approx(60, rel=0.05) and r > 0
    fast = affinity(c, 1.1)
    assert fast.head(11) == pytest.approx(c.head(10) * 1.21)
    assert in_parallel("x2", c, 2).head(20) == pytest.approx(c.head(10))
    assert in_series("s2", c, 2).head(10) == pytest.approx(110)
    assert c.efficiency(18) == pytest.approx(0.8)
    with pytest.raises(ValueError):
        PumpCurve("bad", [(0, 10), (5, 20)])


def test_npsh_available_falls_with_altitude_and_lift():
    sea = npsh_available_m(0, 0, 0)
    assert 10.0 < sea < 10.5
    assert npsh_available_m(2200, -3, 1) < sea - 6
