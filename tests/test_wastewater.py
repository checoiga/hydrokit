from pathlib import Path

import pytest

from hydrokit import cli
from hydrokit.wastewater import limits, machining
from hydrokit.wastewater.machining import Design, Influent

EXAMPLES = Path(__file__).resolve().parent.parent / "examples" / "wastewater"


def test_stokes_by_hand():
    # 60 µm, oil 870 kg/m³ in water at 20 °C (998.2 kg/m³, 1.002 mPa·s):
    # v = 9.807 · 128.2 · (60e-6)² / (18 · 1.002e-3) = 2.51e-4 m/s
    assert machining.stokes_rise_m_s(60, 870, 20) == pytest.approx(2.51e-4, rel=0.01)


def test_stokes_grows_with_droplet_squared():
    assert machining.stokes_rise_m_s(120, 870, 20) / machining.stokes_rise_m_s(60, 870, 20) == pytest.approx(4)


def test_heavier_than_water_oil_rejected():
    with pytest.raises(ValueError):
        machining.stokes_rise_m_s(60, 1010, 20)


def test_equalisation_by_hand():
    # 20 m³/d in 9 h, treated in 16 h: 20 · (1 − 9/16) = 8.75 m³
    assert machining.equalisation_m3(20, 9, 16) == pytest.approx(8.75)
    with pytest.raises(ValueError):
        machining.equalisation_m3(20, 9, 8)


def test_naoh_by_hand():
    # 300 mg/L CaCO3 = 6 meq/L → 240 g/m³ NaOH → 4.8 kg/d for 20 m³/d
    r = machining.design(Influent(20, 9, 100, ph=4.5, acidity_mg_caco3_l=300), Design())
    assert r.naoh_kg_day == pytest.approx(4.80, rel=1e-3)


def test_acidity_from_ph_is_a_lower_bound_and_warns():
    assert machining.acidity_from_ph(3.0) == pytest.approx(50.04)
    r = machining.design(Influent(10, 8, 100, ph=3.0), Design())
    assert any("titrate" in w for w in r.warnings)


def test_chemical_sludge_stoichiometry():
    assert machining.SLUDGE_PER_KG["ferric chloride"] == pytest.approx(0.659, abs=0.001)
    assert machining.SLUDGE_PER_KG["alum"] == pytest.approx(0.262, abs=0.001)


def test_emulsion_needs_more_than_gravity():
    inf = Influent(20, 9, free_oil_mg_l=800, emulsified_oil_mg_l=1500, tss_mg_l=400)
    r = machining.design(inf, Design())
    assert r.effluent_fog_mg_l > limits.NOM_002_SEMARNAT_1996["fats_oils"].monthly
    assert any("polishing stage" in w for w in r.warnings)
    polished = machining.design(inf, Design(polishing="organoclay filter", polishing_oil_removal=0.8))
    assert polished.effluent_fog_mg_l < 50


def test_sludge_mass_balance():
    inf = Influent(10, 8, free_oil_mg_l=0, emulsified_oil_mg_l=500, tss_mg_l=200)
    d = Design(coagulant_mg_l=100, dewatered_solids=None)
    r = machining.design(inf, d)
    oil = 500 * d.daf_oil_removal * 10 / 1000
    tss = 200 * d.daf_tss_removal * 10 / 1000
    chem = 100 * 10 / 1000 * machining.SLUDGE_PER_KG["ferric chloride"]
    assert r.sludge_dry_kg_day == pytest.approx(oil + tss + chem)
    assert r.sludge_l_day == pytest.approx(r.sludge_dry_kg_day / d.float_solids / 1.02)
    assert r.sludge_tank_l == pytest.approx(r.sludge_l_day * d.collection_days * d.storage_margin)


def test_metal_above_limit_is_flagged():
    r = machining.design(Influent(10, 8, 100, metals_mg_l={"Ni": 9.0}), Design())
    assert any("Ni" in w for w in r.warnings)


def test_example_complies_and_cli(capsys):
    name, inf, d = machining.load(EXAMPLES / "machining_shop.toml")
    r = machining.design(inf, d)
    assert all(ok for *_, ok in r.compliance)
    assert cli.main(["wastewater", "report", str(EXAMPLES / "machining_shop.toml"), "--strict"]) == 0
    assert "NOM-002-SEMARNAT-1996" in capsys.readouterr().out
