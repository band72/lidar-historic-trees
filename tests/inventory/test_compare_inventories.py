"""scripts/evaluation/compare_inventories.py: lost, gained and changed trees of two runs."""

import importlib.util
from pathlib import Path

import pytest

pytest.importorskip("pandas")
SCRIPT = Path(__file__).parents[2] / "scripts" / "evaluation" / "compare_inventories.py"
spec = importlib.util.spec_from_file_location("compare_inventories", SCRIPT)
ci = importlib.util.module_from_spec(spec)
spec.loader.exec_module(ci)

HEADER = "status,length_unit,x,y,dbh_cm\n"


def _csv(path, rows):
    path.write_text(HEADER + "".join(",".join(map(str, r)) + "\n" for r in rows))
    return str(path)


def test_lost_gained_and_changed(tmp_path, capsys):
    before = _csv(tmp_path / "a.csv", [("ok", "m", 0, 0, 30), ("ok", "m", 5, 0, 20),
                                       ("warning", "m", 9, 0, 40), ("failed", "m", 20, 0, "")])
    after = _csv(tmp_path / "b.csv", [("ok", "m", 0.1, 0, 33), ("failed", "m", 5, 0, ""),
                                      ("warning", "m", 9, 0, 40), ("ok", "m", 20, 0, 15)])
    assert ci.main([before, after]) == 1
    out = capsys.readouterr().out
    assert "lost 1 (1 ok)" in out and "gained 1 (1 ok)" in out
    assert "moved by more than 1 cm: 1" in out
    assert ci.main([before, after, "--max-lost", "1"]) == 0
    assert ci.main([before, before]) == 0


def test_feet_and_metres_are_compared_in_metres(tmp_path):
    a = _csv(tmp_path / "a.csv", [("ok", "m", 30.48, 0, 30)])
    b = _csv(tmp_path / "b.csv", [("ok", "ft", 100, 0, 30)])
    assert ci.main([a, b]) == 0


def test_an_empty_run_loses_every_tree(tmp_path):
    a = _csv(tmp_path / "a.csv", [("ok", "m", 0, 0, 30)])
    assert ci.main([a, _csv(tmp_path / "b.csv", [])]) == 1
