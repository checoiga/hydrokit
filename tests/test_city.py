import pytest

from hydrokit.catalogs import kor
from hydrokit.city import CitySpec, generate, peak_snapshot, pipe_inventory
from hydrokit.demand import Criteria
from hydrokit.hydraulics.pumps import PumpCurve
from hydrokit.network import Junction, Network, Pipe, Pump, Reservoir, Tank
from hydrokit.simulate import LevelControl, run


@pytest.fixture(scope="module")
def city():
    return generate(CitySpec(population=20_000, seed=3))


def test_criteria_pattern_and_regulation():
    cr = Criteria()
    assert sum(cr.pattern) / 24 == pytest.approx(1.0)
    assert 0.05 < cr.regulation_fraction() < 0.4
    assert cr.factor(7.5) == pytest.approx((cr.pattern[7] + cr.pattern[8]) / 2)
    assert cr.average_lps(86_400) == pytest.approx(200 / 0.75)
    with pytest.raises(ValueError):
        Criteria(min_pressure_m=60, max_pressure_m=50)
    with pytest.raises(ValueError):
        Criteria(pattern=(1.0,) * 23)


def test_generation_is_reproducible():
    a = generate(CitySpec(population=20_000, seed=7))
    b = generate(CitySpec(population=20_000, seed=7))
    assert pipe_inventory(a.net) == pipe_inventory(b.net)
    assert [w.pump for w in a.wells] == [w.pump for w in b.wells]


def test_demand_matches_population_and_losses(city):
    cr = city.criteria
    served = [j for j in city.net.junctions() if j.service]
    assert sum(j.population for j in served) == pytest.approx(20_000)
    assert sum(j.demand_lps for j in served) == pytest.approx(cr.average_lps(20_000))


def test_sources_cover_the_max_day(city):
    cr = city.criteria
    wells = sum(w.duty_lps for w in city.wells)
    assert wells + city.plant_lps >= cr.max_day_lps(20_000)
    for w in city.wells:
        m = kor.find(w.pump)
        assert m.head_m(w.duty_lps * 60) >= w.duty_head_m


def test_peak_hour_meets_minimum_pressure(city):
    snap = peak_snapshot(city.net, city.criteria)
    service = [p for nid, p in snap.pressures.items() if city.net.nodes[nid].service]
    assert min(service) >= city.criteria.min_pressure_m


def test_max_day_is_served_and_tanks_stay_in_range(city):
    r = run(city.net, city.criteria, 48, 0.5, city.controls, demand_multiplier=city.criteria.max_day_factor)
    assert r.guarantee() >= 0.99
    assert all(st.converged for st in r.steps)
    for st in r.steps:
        for f in st.tank_fraction.values():
            assert -1e-9 <= f <= 1 + 1e-9
    assert 0.1 < r.kwh_per_m3 < 1.0


def _filling_net() -> Network:
    net = Network()
    net.add(Reservoir("R", 0, 0, 20.0))
    net.add(Junction("J", 0, 0, 10.0, 0.0))
    net.add(Tank("T", 0, 0, 30.0, 10.0, 2.0, 0.5, 8.0))
    net.add(Pump("P", "R", "J", PumpCurve("p", [(0, 40), (10, 35), (20, 25), (30, 8)])))
    net.add(Pipe("riser", "J", "T", 100, 150))
    return net


def test_tank_level_is_the_integral_of_its_net_inflow():
    net = _filling_net()
    t = net.nodes["T"]
    r = run(net, Criteria(), hours=1.0, step_h=0.25)
    volume = sum(st.tank_inflow_lps["T"] for st in r.steps) * 0.25 * 3.6
    rise = (r.steps[-1].tank_fraction["T"] - (2.0 - 0.5) / 7.5) * 7.5
    assert volume > 0
    assert rise == pytest.approx(volume / t.area_m2, rel=1e-9)


def test_level_control_cycles_the_pump():
    net = _filling_net()
    net.add(Junction("use", 0, 0, 5.0, 8.0))
    net.add(Pipe("draw", "T", "use", 200, 150))
    ctl = LevelControl("P", ("T",), 0.3, 0.9)
    r = run(net, Criteria(pattern=(1.0,) * 24), hours=48, step_h=0.25, controls=[ctl])
    on = [st.pumped_lps["P"] > 0 for st in r.steps]
    switches = sum(1 for a, b in zip(on, on[1:]) if a != b)
    assert switches >= 4
    assert min(st.tank_fraction["T"] for st in r.steps[8:]) > 0.2
    with pytest.raises(ValueError):
        LevelControl("p", ("T",), 0.9, 0.5)


def test_bad_spec_is_refused():
    with pytest.raises(ValueError):
        CitySpec(population=10)
    with pytest.raises(ValueError):
        CitySpec(well_share=1.5)
