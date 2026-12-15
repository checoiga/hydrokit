from pathlib import Path

import pytest

from hydrokit import cli
from hydrokit.building import booster, fixtures
from hydrokit.building.fixtures import Dwelling
from hydrokit.hydraulics import pumps

EXAMPLES = Path(__file__).resolve().parent.parent / "examples" / "building"


def test_hunter_table_points():
    assert fixtures.hunter_gpm(10) == pytest.approx(14.6)
    assert fixtures.hunter_gpm(100) == pytest.approx(43.5)
    # between 19 (19.2) and 20 (19.6)
    assert fixtures.hunter_gpm(19.5) == pytest.approx(19.4)
    assert fixtures.hunter_gpm(0) == 0
    with pytest.raises(ValueError):
        fixtures.hunter_gpm(250)


def test_hunter_is_monotonic():
    values = [fixtures.hunter_gpm(x / 2) for x in range(1, 401)]
    assert all(b >= a for a, b in zip(values, values[1:]))


def test_dwelling_fixture_units_by_hand():
    # 3 × 3.6 + (2.2 + 0.7) + 4 × 1.4 = 19.3
    home = Dwelling(full_bathrooms=3, half_bathrooms=1, kitchen_sinks=1, dishwashers=1,
                    clothes_washers=1, laundry_sinks=1)
    assert home.wsfu == pytest.approx(19.3)


def test_continuous_demand_is_added_not_weighted():
    base = Dwelling(full_bathrooms=2)
    with_hose = Dwelling(full_bathrooms=2, hose_bibbs_in_use=1, irrigation_lpm=30)
    assert with_hose.peak_lpm - base.peak_lpm == pytest.approx(5 * 3.78541 + 30)


def test_negative_counts_rejected():
    with pytest.raises(ValueError):
        Dwelling(full_bathrooms=-1)


def test_set_point_adds_up():
    home = Dwelling(full_bathrooms=2, kitchen_sinks=1)
    b = booster.Building(highest_fixture_m=6, pipe_length_m=30)
    d = booster.design(home, b)
    expected = b.min_fixture_pressure_bar + 6 * booster.BAR_PER_M + d.friction_bar + b.equipment_loss_bar
    assert d.set_point_bar == pytest.approx(expected)
    assert d.pipe_velocity_m_s <= b.max_velocity_m_s
    assert d.tank_precharge_bar == pytest.approx(0.7 * d.set_point_bar)


def test_suction_lift_adds_head():
    home = Dwelling(full_bathrooms=1)
    flooded = booster.design(home, booster.Building(3, 20, suction_head_m=1.0))
    lift = booster.design(home, booster.Building(3, 20, suction_head_m=-2.0))
    assert lift.pump_head_m - flooded.pump_head_m == pytest.approx(3.0)


def test_speed_for_duty_obeys_affinity_laws():
    curve = pumps.PumpCurve("p", [(0, 6.0), (150, 0.0)])
    n = booster.speed_for_duty(curve, 50, 2.5)
    assert n is not None
    assert n * n * curve.pressure(50 / n) == pytest.approx(2.5, rel=1e-3)
    assert booster.speed_for_duty(curve, 140, 5.0) is None


def test_undersized_pump_is_flagged():
    home = Dwelling(full_bathrooms=4, hose_bibbs_in_use=2)
    weak = pumps.PumpCurve.from_head("weak", [(0, 20), (60, 10), (80, 0)])
    d = booster.design(home, booster.Building(9, 40), weak)
    assert d.pump_speed_at_peak is None
    assert any("cannot reach" in w for w in d.warnings)


def test_example_report_and_cli(capsys):
    name, home, bldg, curve, eff = booster.load(EXAMPLES / "house_three_bathrooms.toml")
    d = booster.design(home, bldg, curve, eff)
    assert home.wsfu == pytest.approx(19.3)
    assert 0.5 < d.pump_speed_at_peak < 0.95
    assert cli.main(["house", "report", str(EXAMPLES / "house_three_bathrooms.toml")]) == 0
    assert "Set point" in capsys.readouterr().out
    assert cli.main(["house", "demand", "--full", "3", "--half", "1", "--washers", "1"]) == 0
