import math

import pytest

from hydrokit.spray import designer, nozzles, station

EXAMPLE = "examples/rinse_design/pallet_both_sides_with_pocket.toml"


def _brief(**kw):
    base = dict(
        height_m=1.0,
        conveyor_speed_m_min=1.5,
        distance_min_m=0.15,
        distance_max_m=0.45,
        manual=station.ManualReference(110, 5.7, 60, 1.2, 25, 2.0),
    )
    base.update(kw)
    return designer.Brief(**base)


def test_example_meets_every_rule():
    d = designer.design(designer.load(EXAMPLE))
    o = d.best
    assert o is not None and o.passes
    b = d.brief
    # Dose per face from first principles: nozzles on a face × flow / area rate.
    per_face = sum(br.layout.nozzle_count for br in o.result.bars if br.bar.face == "side A")
    q = o.result.bars[0].flow_per_nozzle_lpm
    assert o.dose == pytest.approx(per_face * q / (b.conveyor_speed_m_min * b.height_m), rel=1e-6)
    assert o.dose >= b.target_dose
    assert o.impact_far_bar >= b.target_impact
    assert o.result.point.pump_pressure_bar * (1 + b.margin) <= b.max_pump_bar
    # Every cavity surface reached in the full check.
    st = designer._station(b, o.result.bars[0].bar.nozzle, o.pressure_bar, o.cavity_tilt_deg,
                           b.distance_min_m, d.supply, True, o.oscillating)
    assert all(c.coverage >= 0.95 for c in station.evaluate(st).cavity)


def test_chosen_is_cheapest_passing_option():
    d = designer.design(designer.load(EXAMPLE))
    passing = [o for o in d.options if o.passes]
    assert d.best.score == min(o.score for o in passing)


def test_fixed_spacing_set_at_nearest_distance():
    d = designer.design(_brief(oscillation_stroke_m=0, rotary=False, fan_angles=[40]))
    bar = next(b for b in d.best.result.bars if b.bar.tilt_deg == 0)
    width = 2 * 0.15 * math.tan(math.radians(20))
    assert bar.layout.footprint_width_m == pytest.approx(width)
    assert bar.layout.overlap_fraction >= 0.3 - 1e-9


def test_no_cavity_gives_two_bars_per_side():
    d = designer.design(_brief(sides=1))
    assert len(d.best.result.bars) == 2


def test_oscillation_rule_blocks_fast_strokes():
    d = designer.design(_brief(rotary=False, fan_angles=[15], max_strokes_per_min=5))
    osc = [o for o in d.options if o.oscillating]
    assert osc and not osc[0].passes
    assert any("strokes/min" in r for r in osc[0].reasons)


def test_higher_dose_factor_needs_more_water():
    a = designer.design(_brief(sides=1, dose_factor=1.0))
    b = designer.design(_brief(sides=1, dose_factor=10.0))
    assert b.best.result.point.flow_lpm > a.best.result.point.flow_lpm
    assert b.best.dose >= 10 * a.brief.manual.dose_l_per_m2


def test_station_file_round_trip():
    d = designer.design(designer.load(EXAMPLE))
    import tomllib

    st = station.from_dict(tomllib.loads(designer.station_toml(d)))
    r = station.evaluate(st)
    assert r.point.flow_lpm == pytest.approx(d.best.result.point.flow_lpm, rel=0.01)


def test_bad_brief_is_rejected():
    with pytest.raises(ValueError):
        _brief(distance_min_m=0.5, distance_max_m=0.2)
