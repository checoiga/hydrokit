from pathlib import Path

import pytest

from hydrokit import cli
from hydrokit.treatment import chlorination, filtration, report, ro, scaling, softener
from hydrokit.treatment.analysis import WaterAnalysis
from hydrokit.treatment.standards import NOM_127_SSA1_2021

EXAMPLES = Path(__file__).resolve().parent.parent / "examples" / "water"


def _water(**ions) -> WaterAnalysis:
    return WaterAnalysis("test", ph=7.6, temperature_c=25.0, ions=ions)


# ---- analysis and scaling --------------------------------------------------------


def test_hardness_by_hand():
    # 40.08 mg/L Ca = 2 meq/L = 100 mg/L as CaCO3
    assert _water(Ca=40.08).total_hardness == pytest.approx(100.0, rel=1e-3)


def test_ion_balance_and_unknown_ions():
    w = _water(Na=22.99, Cl=35.45)
    assert w.ion_balance_error == pytest.approx(0.0, abs=1e-9)
    with pytest.raises(ValueError):
        _water(Xx=1)


def test_calculated_tds_counts_bicarbonate_as_carbonate():
    w = _water(Ca=40, HCO3=100)
    assert w.tds_calculated == pytest.approx(40 + 100 * 0.4917)


def test_langelier_by_hand():
    # Ca 120 mg/L (300 as CaCO3), HCO3 250 (205 as CaCO3), TDS 800, 25 °C, pH 7.6
    w = WaterAnalysis("lsi", 7.6, 25.0, {"Ca": 120, "HCO3": 250}, tds_measured=800)
    assert scaling.langelier_index(w) == pytest.approx(0.41, abs=0.01)
    assert scaling.ryznar_index(w) == pytest.approx(2 * (7.6 - 0.41) - 7.6, abs=0.02)


def test_no_calcium_means_no_carbonate_scaling():
    assert scaling.langelier_or_none(_water(Na=100, Cl=154)) == float("-inf")


def test_silica_solubility_at_25c():
    assert scaling.silica_solubility(25) == pytest.approx(117, abs=2)


# ---- softener --------------------------------------------------------------------


def test_softener_by_hand():
    # 300 mg/L × 10 m³/d = 3 kg/d; 3 days at ~61.8 g/L → 146 L → 5.5 ft³
    s = softener.size_softener(300, 10, days_between_regenerations=3)
    assert s.hardness_load_g_per_day == pytest.approx(3000)
    assert s.resin_ft3 == 5.5
    assert s.days_between_regenerations >= 3


def test_softener_grows_for_peak_flow():
    small = softener.size_softener(100, 2)
    big = softener.size_softener(100, 2, peak_flow_m3_per_h=10)
    assert big.resin_liters >= 10 * 1000 / softener.MAX_SERVICE_BV_PER_H


# ---- reverse osmosis -----------------------------------------------------------


def test_log_mean_and_concentration_factor_by_hand():
    assert ro.log_mean_factor(0.75) == pytest.approx(1.8484, rel=1e-4)
    assert ro.concentration_factor(0.75, 0.99) == pytest.approx(3.9445, rel=1e-4)


def test_mass_balance_closes():
    w = WaterAnalysis("w", 7.2, 25, {"Na": 200, "Cl": 308}, tds_measured=508)
    p = ro.project(w, 1.0, recovery=0.7)
    salt_in = p.feed_m3h * w.tds
    salt_out = p.permeate_m3h * p.permeate_tds + p.concentrate_m3h * p.concentrate_tds
    assert salt_out == pytest.approx(salt_in, rel=1e-9)


def test_hard_water_limits_recovery():
    soft = WaterAnalysis("soft", 7.5, 25, {"Ca": 20, "HCO3": 100, "Na": 100, "Cl": 120})
    hard = WaterAnalysis("hard", 7.5, 25, {"Ca": 200, "HCO3": 400, "Na": 100, "Cl": 120})
    assert ro.max_recovery(hard) < ro.max_recovery(soft)
    assert ro.max_recovery(hard, limits=ro.ScalingLimits.with_antiscalant()) > ro.max_recovery(hard)


def test_element_choice_and_chlorine_warning():
    w = WaterAnalysis("w", 7.2, 25, {"Na": 200, "Cl": 308}, free_chlorine=0.5)
    assert ro.project(w, 0.3).element_model == "4040"
    p = ro.project(w, 5.0)
    assert p.element_model == "8040"
    assert any("dechlorinate" in x for x in p.warnings)


# ---- filtration and chlorination ---------------------------------------------


def test_media_filter_by_hand():
    # 10 m³/h at 12 m/h needs 0.833 m²; a 42" tank has 0.894 m²
    f = filtration.media_filter(10)
    assert f.tank_diameter_in == 42 and f.tanks == 1
    assert f.service_rate_m_h <= 12


def test_carbon_volume_from_ebct():
    c = filtration.carbon_filter(2.0, ebct_min=4.0)
    assert c.bed_volume_l == pytest.approx(133.3, rel=1e-3)


def test_chlorination_by_hand():
    # 10 m³/h × 24 h × 1.5 mg/L = 360 g/d of Cl2 → 2.77 L/d of 13 % hypochlorite
    c = chlorination.design(10, 24, demand_mg_l=0.5, residual_mg_l=1.0)
    assert c.chlorine_kg_day == pytest.approx(0.36)
    assert c.product_per_day == pytest.approx(360 / 130)
    # CT 15 at 1 mg/L = 15 min; 10 m³/h · 0.25 h / 0.3 = 8.33 m³
    assert c.contact_volume_m3 == pytest.approx(8.333, rel=1e-3)


def test_chlorine_demand_from_iron_and_manganese():
    assert chlorination.estimated_demand(1.0, 1.0, 0.0) == pytest.approx(1.93)


def test_blend_fraction():
    assert chlorination.blend_fraction(500, 10, 300) == pytest.approx(200 / 490)
    assert chlorination.blend_fraction(200, 10, 300) == 0.0


def test_nom127_nitrate_conversion():
    assert NOM_127_SSA1_2021.nitrate_no3 == pytest.approx(48.7, abs=0.1)


# ---- treatment train -----------------------------------------------------------


def _steps(path: Path) -> list[str]:
    w, d = report.load(path)
    return [s.name for s in report.propose(w, d)]


def test_potable_train_filters_softens_and_chlorinates():
    names = _steps(EXAMPLES / "hypothetical_well_potable.toml")
    assert names[0].startswith("Pre-chlorination")
    assert "Softener" in names and names[-1] == "Chlorination"
    assert "Reverse osmosis" not in names


def test_purified_train_uses_ro_and_uv():
    names = _steps(EXAMPLES / "hypothetical_well_purified.toml")
    assert "Reverse osmosis" in names and "Activated carbon" in names
    assert names[-1] == "UV disinfection"


def test_potable_water_over_the_tds_limit_gets_partial_ro():
    w = WaterAnalysis("salty", 7.4, 25, {"Ca": 60, "Na": 400, "Cl": 500, "HCO3": 200, "SO4": 150})
    steps = report.propose(w, report.Design(purpose="potable", flow_m3h=5))
    ro_step = next(s for s in steps if s.name == "Reverse osmosis")
    assert "of the flow" in ro_step.details[0]


def test_cli_water_and_pump(capsys):
    assert cli.main(["water", "report", str(EXAMPLES / "hypothetical_well_potable.toml")]) == 0
    assert "NOM-127-SSA1-2021" in capsys.readouterr().out
    assert cli.main(["water", "chlorine", "--flow", "10", "--hours", "18"]) == 0
    assert cli.main(["pump", "npsh", "--altitude", "0", "--static", "-3", "--loss", "0.5", "--npshr", "4"]) == 0
    assert cli.main(["pump", "npsh", "--altitude", "2000", "--static", "-6", "--loss", "1", "--npshr", "4"]) == 1


def test_report_renders_water_without_calcium():
    w = WaterAnalysis("soft", 7.0, 25, {"Na": 100, "Cl": 154})
    assert "LSI not defined" in report.render(w, report.Design())
