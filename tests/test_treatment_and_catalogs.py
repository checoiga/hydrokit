import pytest

from hydrokit.catalogs import altamira_tx, drives, kor, surface, tanks, trust
from hydrokit.treatment import plant as tp
from hydrokit.treatment.analysis import WaterAnalysis
from hydrokit.treatment.scaling import langelier_or_none


def test_catalogues_load_and_curves_pass_their_points():
    assert len(kor.models()) == 249
    assert len(altamira_tx.models()) == 167
    assert len(surface.models()) == 21
    assert trust.motors() and tanks.tanks() and drives.drives()
    for m in kor.models():
        assert m.head_m(0) == pytest.approx(m.shutoff_m)
        curve = m.curve()
        assert curve.max_flow == pytest.approx(m.curve_max_lpm / 60)


def test_well_pump_choice_meets_the_duty_with_least_power():
    m = kor.best(40 * 60, 120)
    assert m.head_m(2400) >= 120
    others = kor.select(2400, 120, count=1000)
    assert kor.shaft_kw(m, 2400) == pytest.approx(min(kor.shaft_kw(o, 2400) for o in others))
    assert kor.best(500 * 60, 120) is None


def test_booster_pump_choice():
    found = altamira_tx.select(30 * 60, 40)
    assert found and all(m.head_m(1800) >= 40 for m in found)
    assert altamira_tx.select(30 * 60, 4000) == []


def test_well_water_gets_sand_iron_and_scale_steps():
    res = tp.train(tp.example_well(), 100)
    steps = [u.step for u in res.units]
    assert steps[0] == "sand separator"
    assert "iron/manganese oxidation and filtration" in steps
    assert "scale control" in steps
    assert steps[-1] == "chlorination"


def test_dam_water_gets_clarification_and_corrosion_control():
    res = tp.train(tp.example_dam(), 80)
    steps = [u.step for u in res.units]
    assert "coagulation, settling and filtration" in steps
    assert "corrosion control" in steps
    assert res.chlorine_kg_day == pytest.approx(2.5 * 80 * 3.6 * 24 / 1000)


def test_clean_balanced_water_only_needs_chlorine():
    w = WaterAnalysis("clean", 7.8, 20, {"Ca": 40, "Mg": 8, "Na": 15, "HCO3": 150, "SO4": 20, "Cl": 15})
    res = tp.train(tp.SourceWater(w), 50)
    assert [u.step for u in res.units] == ["chlorination"]


def test_blend_is_flow_weighted():
    a = tp.example_well().analysis
    b = tp.example_dam().analysis
    m = tp.blend([(a, 3.0), (b, 1.0)])
    assert m.get("Ca") == pytest.approx(0.75 * a.get("Ca") + 0.25 * b.get("Ca"))
    assert min(a.ph, b.ph) <= m.ph <= max(a.ph, b.ph)
    assert langelier_or_none(b) < langelier_or_none(m) < langelier_or_none(a)
    with pytest.raises(ValueError):
        tp.blend([(a, 0.0)])


def test_chlorine_decay():
    trig = tp.Triggers()
    hours = tp.max_age_for_residual(trig)
    assert tp.residual_after(hours, trig.residual_target_mg_l, trig.chlorine_decay_per_day) == pytest.approx(
        trig.residual_min_mg_l)
