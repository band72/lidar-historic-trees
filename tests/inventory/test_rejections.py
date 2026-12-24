"""Why objects were rejected: counts by reason, with the setting to try."""

import os
import subprocess
import sys

import numpy as np

from forest_inventory_pipeline import inventory as inv
from forest_inventory_pipeline.records import TreeRecord


def rec(tid, status, msg=""):
    return TreeRecord(tree_id=tid, status=status, x=0.0, y=0.0, ground_z=0.0, breast_height=1.3,
                      bh_elevation=1.3, n_points=100, message=msg)


def test_reasons_are_counted_and_point_at_a_setting():
    recs = [
        rec(1, "failed", "fitted axis tilt 30.2 deg exceeds max 22.5 deg"),
        rec(2, "failed", "fitted axis tilt 55.4 deg exceeds max 22.5 deg"),
        rec(3, "failed", "only 12 points in the breast-height band [1.05, 1.55] m (need 30)"),
        rec(4, "failed", "not trunk-like: only 40% of points between 1 m and the crown lie on "
                         "the trunk surface; only 300 points per m^2 on the seen trunk surface"),
        rec(5, "failed", "under a roof: 41% of the material around 2.4 m above it lies on one plane"),
        rec(6, "failed", "something new and unexpected"),
        rec(7, "ok"), rec(8, "warning", "low arc coverage"), rec(9, "excluded", "by reviewer"),
    ]
    rows = inv.rejection_summary(recs)
    assert (rows[0]["reason"], rows[0]["count"]) == ("lean beyond the limit", 2)  # most common first
    assert [r["count"] for r in rows] == sorted((r["count"] for r in rows), reverse=True)
    by = {r["reason"]: r for r in rows}
    assert by["lean beyond the limit"]["count"] == 2 and "Max stem tilt" in by["lean beyond the limit"]["setting"]
    assert by["point density too low"]["count"] == 1 and by["too little of the cluster on the trunk"]["count"] == 1
    assert by["under a roof (post)"]["count"] == 1
    assert by["other"]["count"] == 1  # unknown messages are not lost
    assert sum(r["count"] for r in rows) == 7  # 6 rejected objects, one with two reasons
    assert inv.rejection_summary([rec(1, "ok")]) == []


def test_cli_logs_the_rejection_summary(tmp_path):
    from forest_inventory_pipeline.synthetic import make_plot

    plot = make_plot(n_trees=5, seed=6)
    rng = np.random.default_rng(0)  # a shrub-like blob the checks reject
    gx, gy = plot.points[:, 0].min() + 3.0, plot.points[:, 1].min() + 3.0
    gz = float(np.percentile(plot.points[:, 2], 5))
    np.save(tmp_path / "p.npy", np.vstack([plot.points, rng.normal(0, 0.35, (6000, 3)) + [gx, gy, gz + 1.7]]))
    res = subprocess.run([sys.executable, "-m", "forest_inventory_pipeline.fip", "inventory",
                          str(tmp_path / "p.npy"), "-o", str(tmp_path / "o"), "-e", "csv"],
                         capture_output=True, text=True,
                         env={**os.environ, "COLUMNS": "250", "LOG_LEVEL": "info"})
    assert res.returncode == 0, res.stdout + res.stderr
    assert "rejected" in res.stdout and "why:" in res.stdout


# --- airborne crown-fit guard ------------------------------------------------------------


def _fit(tid, status, dbh):
    r = rec(tid, status)
    r.dbh = dbh
    return r


def test_airborne_crown_fit_is_detected():
    """The USGS airborne run: every fit a warning, mean DBH 90.7 in (2.3 m)."""
    recs = [_fit(i, "warning", 2.3 + 0.01 * i) for i in range(8)] + [rec(99, "failed")]
    check = inv.airborne_crown_fit_check(recs)
    assert check and check["fitted"] == 8 and check["warning_share"] == 1.0
    assert check["median_dbh_m"] > 2.0
    assert "Airborne canopy screening" in inv.airborne_suggestion(check)


def test_ordinary_runs_are_not_flagged():
    big_ok = [_fit(i, "ok", 1.5) for i in range(10)]
    assert inv.airborne_crown_fit_check(big_ok) is None  # big trees, but measured fine
    small_warn = [_fit(i, "warning", 0.3) for i in range(10)]
    assert inv.airborne_crown_fit_check(small_warn) is None  # all warnings, plausible DBH
    mixed = [_fit(i, "warning", 1.5) for i in range(9)] + [_fit(9, "ok", 1.5)]
    assert inv.airborne_crown_fit_check(mixed) is None  # 90 % is not "more than 90 %"
    assert inv.airborne_crown_fit_check([_fit(i, "warning", 2.0) for i in range(4)]) is None  # too few
    assert inv.airborne_crown_fit_check([]) is None


def test_airborne_finding_is_recorded_in_exports_and_run_json(tmp_path):
    import json

    from forest_inventory_pipeline.traits.dbh.robust_fit import FitParams

    recs = [_fit(i, "warning", 2.4) for i in range(6)]
    ctx = inv.context_for("airborne.laz", FitParams())
    inv.export_records(recs, tmp_path, ["csv"], ctx)
    meta = json.loads((tmp_path / "run.json").read_text())
    assert meta["warnings"][0]["code"] == "airborne_crown_fit" and meta["warnings"][0]["fitted"] == 6
    assert inv.AIRBORNE_ROW_NOTE in (tmp_path / "trees.csv").read_text()
    assert all(inv.AIRBORNE_ROW_NOTE not in r.message for r in recs)  # callers' records untouched
    # an ordinary run has neither
    ok = [_fit(i, "ok", 0.3) for i in range(6)]
    inv.export_records(ok, tmp_path / "ok", ["csv"], ctx)
    assert "warnings" not in json.loads((tmp_path / "ok" / "run.json").read_text())
