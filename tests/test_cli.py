from hydrokit.cli import main


def test_pumps_command(capsys):
    assert main(["pumps", "--flow", "40", "--head", "120"]) == 0
    assert "KOR" in capsys.readouterr().out
    assert main(["pumps", "--flow", "30", "--head", "40", "--kind", "booster"]) == 0
    assert main(["pumps", "--flow", "900", "--head", "40"]) == 1


def test_simulate_command_writes_a_report(tmp_path):
    out = tmp_path / "r.md"
    assert main(["simulate", "--population", "20000", "--seed", "2", "--hours", "24", "--step", "0.5",
                 "--out", str(out)]) == 0
    text = out.read_text(encoding="utf-8")
    for part in ("## Wells", "## Simulation", "Supply guarantee", "## Treatment"):
        assert part in text


def test_bad_input_returns_2(capsys):
    assert main(["design", "--population", "500"]) == 2
    assert "error" in capsys.readouterr().err
