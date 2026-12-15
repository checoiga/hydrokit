from pathlib import Path

import pytest

from hydrokit import cli
from hydrokit.hydraulics.pipes import Pipe, hazen_williams_loss_m
from hydrokit.pumping import irrigation, well

EXAMPLES = Path(__file__).resolve().parent.parent / "examples" / "pumping"


def test_hazen_williams_by_hand():
    # 5 L/s in 100 mm PVC (C 150) over 100 m:
    # 10.67 · 100 · 5.47e-5 / (10719 · 1.349e-5) = 0.404 m
    assert hazen_williams_loss_m(300, 100, 100, 150) == pytest.approx(0.404, rel=0.01)


def test_pipe_methods_agree_roughly_for_pvc():
    hw = Pipe(100, 100, "pvc", method="hazen-williams").loss_m(300)
    dw = Pipe(100, 100, "pvc").loss_m(300)
    assert hw == pytest.approx(dw, rel=0.15)


def test_christiansen_factor():
    # m = 1.852, N = 10: 1/2.852 + 1/20 + √0.852/600 = 0.4022
    assert irrigation.christiansen_factor(10) == pytest.approx(0.4022, abs=1e-4)
    assert irrigation.christiansen_factor(1) == pytest.approx(1.0, abs=0.05)


def test_lateral_inlet_pressure_rule():
    spr = irrigation.Sprinkler("s", 20, 3.0)
    res = irrigation.lateral(spr, 10, 12, 54.2, elevation_change_m=1.0)
    expected = 3.0 + 0.75 * res.friction_bar + 0.5 * 1.0 * irrigation.BAR_PER_M
    assert res.inlet_pressure_bar == pytest.approx(expected)
    assert res.ok


def test_smallest_lateral_diameter():
    spr = irrigation.Sprinkler("s", 20, 3.0)
    # 200 L/min: 35.1 mm still varies 49 %, so 52.5 mm is the first that passes
    d, res = irrigation.smallest_diameter(spr, 10, 12, [20, 26.6, 35.1, 52.5])
    assert d == 52.5 and res.ok
    with pytest.raises(ValueError):
        irrigation.smallest_diameter(spr, 40, 12, [15])


def test_tdh_adds_up():
    s = well.load(EXAMPLES / "well_to_tank.toml")
    q = s.design_flow_lpm
    assert q == pytest.approx(300)
    assert s.tdh_m(q) == pytest.approx(sum(s.breakdown_m(q).values()))
    # drawdown = 5 L/s ÷ 1.5 L/s/m
    assert s.well.drawdown_m(q) == pytest.approx(3.333, rel=1e-3)


def test_operating_point_lies_on_both_curves():
    s = well.load(EXAMPLES / "well_to_tank.toml")
    curve, _, _ = s.pump_candidates[1]
    q, h = well.operating_point(s, curve)
    assert h == pytest.approx(s.tdh_m(q), abs=0.05)


def test_recommendation_is_smallest_acceptable_motor():
    s = well.load(EXAMPLES / "well_to_tank.toml")
    best = well.recommend(s)
    assert best is not None and best.motor_hp == 7.5


def test_shallow_pump_is_flagged():
    s = well.load(EXAMPLES / "well_to_tank.toml")
    s.well.pump_setting_m = 44  # pumping level is 43.3 m
    curve, eff, hp = s.pump_candidates[1]
    assert any("submergence" in w for w in well.check_pump(s, curve, eff, hp).warnings)


def test_irrigation_flow_set_by_sprinklers():
    s = well.load(EXAMPLES / "well_to_sprinklers.toml")
    assert s.design_flow_lpm == pytest.approx(400)
    # pressure required at the field grows with the square of the flow
    p1 = s.discharge.required_pressure_bar(400)
    assert s.discharge.required_pressure_bar(800) == pytest.approx(4 * p1)


def test_cli_well(capsys):
    assert cli.main(["well", "report", str(EXAMPLES / "well_to_sprinklers.toml")]) == 0
    assert "Recommended" in capsys.readouterr().out
    assert cli.main(["well", "lateral", "--flow", "20", "--pressure", "3", "--count", "10", "--spacing", "12"]) == 0
