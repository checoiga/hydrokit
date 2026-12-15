import math

import pytest

from hydrokit.spray import designer, optimize

EXAMPLE = "examples/rinse_design/pallet_both_sides_with_pocket.toml"


def test_evaluate_moves_the_pipes_and_keeps_the_pocket_depth():
    b = designer.load(EXAMPLE)
    t = optimize.evaluate(b, optimize.Point(0.15, 2, 4))
    assert t.ok and t.shaft_kw > 0
    assert t.design.brief.distance_min_m == pytest.approx(0.15)
    assert t.design.brief.distance_max_m == pytest.approx(0.15 + b.cavity.depth_m)
    assert t.option.passes
    expected = t.option.result.hydraulic_kw * (1 + b.margin) ** 2 / b.pump_efficiency
    assert t.shaft_kw == pytest.approx(expected)


def test_small_search_finds_a_passing_layout_no_worse_than_its_starts():
    b = designer.load(EXAMPLE)
    seen = []
    s = optimize.search(b, distance_range=(0.12, 0.20), zones=1, starts=2, steps=3, seed=3,
                        progress=lambda n, t: seen.append(t))
    assert s.best is not None and s.evaluations == len(seen) <= 5
    ok = [t.shaft_kw for t in seen if t.ok]
    assert s.best.shaft_kw == pytest.approx(min(ok))
    assert 0.12 <= s.best.point.distance_m <= 0.20
    assert s.best.point.bars <= b.max_bars
    text = optimize.render(s)
    assert "Smallest pump search" in text and "(best)" in text


def test_bad_range():
    with pytest.raises(ValueError):
        optimize.search(designer.load(EXAMPLE), distance_range=(0.5, 0.2))


def test_from_dict():
    kw = optimize.from_dict({"search": {"distance_from_m": 0.1, "distance_to_m": 0.6, "zones": 3, "seed": 7}})
    assert kw == {"distance_range": (0.1, 0.6), "zones": 3, "seed": 7}
    assert math.isinf(optimize.Trial(optimize.Point(0.1, 1, 2), math.inf, None, None).shaft_kw)


def test_gui_runs_the_search_when_the_section_is_on():
    import tomllib

    from hydrokit.gui import server
    cfg = tomllib.load(open(EXAMPLE, "rb"))
    cfg["search"] = {"distance_from_m": 0.14, "distance_to_m": 0.17, "zones": 1, "starts": 1, "steps": 2}
    out = server.calc_rinse(cfg)
    assert out["summary"][0]["label"] == "Smallest pump found"
    assert "Smallest pump search" in out["report"] and out["diagram"].startswith("<svg")
