"""No trunk measured, but a crown above: a low-probability tree at that position (canopy.py)."""

import csv
import math
from dataclasses import replace

import numpy as np
import pytest

from forest_inventory_pipeline import canopy, georef, merge, tiling
from forest_inventory_pipeline import inventory as inv
from forest_inventory_pipeline.errors import ParameterError
from forest_inventory_pipeline.records import STATUS_CANOPY, TreeRecord
from forest_inventory_pipeline.structures import OverheadIndex
from forest_inventory_pipeline.traits.dbh.robust_fit import FitParams

RNG = np.random.default_rng(3)


def leaves(x=0.0, y=0.0, n=6000):
    p = RNG.normal(size=(n, 3))
    p *= (RNG.uniform(0, 1, n) ** (1 / 3) / np.linalg.norm(p, axis=1))[:, None]
    return p * [2.5, 2.5, 2.0] + [x, y, 6.0]


def column(x=0.0, y=0.0, lo=1.0, hi=4.5, n=1500):
    """Something ragged that rises to the crown but is no measurable trunk."""
    return np.c_[RNG.normal(x, 0.15, n), RNG.normal(y, 0.15, n), RNG.uniform(lo, hi, n)]


def roof(n=9000):
    q = RNG.uniform(-3, 3, (n, 2))
    return np.c_[q, 4.5 + 0.6 * q[:, 0] + RNG.normal(0, 0.005, n)]


def wall(n=9000):
    return np.c_[RNG.uniform(-3, 3, n), RNG.normal(0, 0.005, n), RNG.uniform(1, 8, n)]


def rec(tid=1, x=0.0, y=0.0, status="failed", message="fitted axis tilt 40 deg exceeds", **kw):
    return TreeRecord(tree_id=tid, status=status, x=x, y=y, ground_z=0.0, breast_height=1.3,
                      bh_elevation=1.3, n_points=100, message=message, **kw)


def statuses(records, *clouds):
    return [r.status for r in canopy.keep_crowned(records, OverheadIndex(np.vstack(clouds)))]


def test_a_rejected_trunk_under_a_crown_is_a_position_without_a_dbh():
    out = canopy.keep_crowned([rec()], OverheadIndex(np.vstack([leaves(), column()])))[0]
    assert out.status == STATUS_CANOPY and out.located and not out.fitted
    assert math.isnan(out.dbh) and (out.x, out.y) == (0.0, 0.0)
    assert "low probability" in out.message and "tilt 40 deg" in out.message


@pytest.mark.parametrize("clouds", [
    (column(),),  # nothing above
    (leaves(),),  # nothing leads up to the crown
    (leaves(), column(hi=2.4)),  # a shrub under somebody else's crown
    (roof(), column()),
    (wall(),),
])
def test_without_a_crown_it_rises_into_it_stays_rejected(clouds):
    assert statuses([rec()], *clouds) == ["failed"]


@pytest.mark.parametrize("message", [
    "under a roof: 40% of the material", "a post, not a trunk: a bare shaft",
    "part of a wall: 40%", "rejected: bare column to 8 m",
    "not trunk-like: only reaches 2.0 m", "DBH 5.0 cm is below the minimum of 10.0 cm",
])
def test_what_was_recognised_as_something_else_stays_rejected(message):
    assert statuses([rec(message=message)], leaves(), column()) == ["failed"]


def test_one_per_spot_and_none_beside_a_measured_tree():
    crowd = [rec(1, 0, 0), rec(2, 0.5, 0), rec(3, 0, 0.5)]
    assert sorted(statuses(crowd, leaves(), column())) == [STATUS_CANOPY, "failed", "failed"]
    measured = rec(4, 1.5, 0, "ok", "", dbh=0.4)
    assert statuses([rec(), measured], leaves(), column()) == ["failed", "ok"]


def test_the_fit_applies_it_and_it_can_be_switched_off():
    ground = np.c_[np.mgrid[-4:4:0.25, -4:4:0.25].reshape(2, -1).T, np.zeros(1024)]
    trees, over = {1: column(hi=4.0)}, OverheadIndex(np.vstack([leaves(), column()]))
    on = inv.fit_trees(trees, ground, FitParams(), overhead=over)
    off = inv.fit_trees(trees, ground, FitParams(canopy_fallback=False), overhead=over)
    assert [r.status for r in on] == [STATUS_CANOPY] and [r.status for r in off] == ["failed"]
    s = inv.summarize(on)
    assert s["canopy"] == 1 and s["ok"] == 0 and s["basal_area_m2"] == 0
    with pytest.raises(ParameterError, match="canopy_min_height"):
        FitParams(canopy_min_height=1.0)


def test_a_reviewer_can_confirm_or_exclude_it():
    r = rec(status=STATUS_CANOPY)
    assert inv.apply_additions([r], {1: "trunk seen"})[0].status == "added"
    assert inv.apply_exclusions([r], {1: "shrub"})[0].status == "excluded"


def test_tiles_do_not_count_one_crown_twice():
    tiles = tiling.plan_tiles((0, 0, 40, 20), size=20, overlap=5)
    a, b = tiles[:2]
    msg = canopy.message("tilt", 8.0)
    out = tiling.assemble([(a, [rec(1, 19.0, 5, STATUS_CANOPY, msg)]),
                           (b, [rec(1, 21.0, 5, STATUS_CANOPY, msg)])])
    assert sorted(r.status for r in out) == [STATUS_CANOPY, "failed"]
    assert next(r for r in out if r.status == "failed").message == "tilt"


def test_exports_name_it(tmp_path):
    r = rec(status=STATUS_CANOPY)
    row = {**r.to_row(), "lat": "30.0", "lon": "-81.0", "position_sd_m": "0.5"}
    georef.write_outputs([row], list(row), tmp_path)
    assert "T1 canopy" in (tmp_path / "trees.gpx").read_text()
    sheet = list(csv.DictReader((tmp_path / georef.FIELD_SHEET).open()))
    assert sheet[0]["status"] == "canopy" and sheet[0]["predicted_dbh_cm"] == ""
    ezdxf = pytest.importorskip("ezdxf")
    inv.export_records([r], tmp_path, ["dxf"], inv.context_for("test", FitParams()))
    layers = {e.dxf.layer for e in ezdxf.readfile(tmp_path / "trees.dxf").modelspace()}
    assert "FIP_CANOPY" in layers and "FIP_DBH" not in layers


def tree(run, tid, north, status="ok", dbh=0.4):
    nan = math.nan
    lat = 30.0 + north / 110_850
    ok = status != STATUS_CANOPY
    return merge.Tree(run, tid, lat, -81.0, 0.3, status, dbh if ok else nan,
                      dbh - 0.02 if ok else nan, dbh + 0.02 if ok else nan, "", "")


@pytest.mark.parametrize("order", [1, -1])
def test_merging_runs_keeps_the_measured_tree_over_the_crown(order):
    trees = [tree("a", 1, 0.0), tree("b", 1, 2.0, STATUS_CANOPY), tree("b", 2, 20.0, STATUS_CANOPY),
             tree("a", 2, 21.0, STATUS_CANOPY)]
    out = merge.merge_trees(trees[::order]).trees
    assert sorted(t.status for t in out) == [STATUS_CANOPY, "ok"]


def test_a_crown_never_hides_that_two_runs_measured_the_same_tree():
    trees = [tree("a", 1, 0.0), tree("a", 2, 1.0, STATUS_CANOPY), tree("b", 1, 0.8)]
    out = merge.merge_trees(trees).trees
    assert [t.status for t in out] == ["ok"]


def test_the_map_shows_it_as_low_probability():
    from forest_inventory_pipeline.app import results_view, styles

    units = styles.DisplayUnits("m")
    df = results_view.records_frame([rec(status=STATUS_CANOPY)], units)
    fig = results_view.plot_map(df, None, units)
    marker = fig.data[0].marker  # white with a grey outline: a crown, no trunk
    assert (marker.symbol, marker.color, marker.line.color) == ("circle", "#ffffff", "#808080")
    assert "low probability" in next(t for t in fig.data if t.text is not None).text[0]
    assert len(results_view.plot_dbh_ci(df, None, units).data) == 0


# --------------------------------------------------------------------------- coverage


def partial(share, n=9000):
    t = RNG.uniform(0, 2 * np.pi * share, n)
    r = 0.2 + RNG.normal(0, 0.004, n)
    return np.c_[r * np.cos(t), r * np.sin(t), RNG.uniform(1.0, 4.0, n)]


def test_a_trunk_seen_over_half_its_outline_passes_and_says_so():
    from forest_inventory_pipeline.traits.dbh.robust_fit import fit_stem

    assert FitParams().min_arc_coverage == 0.4
    s = fit_stem(partial(0.5), FitParams())
    assert s.status == "ok" and any("50%" in n or "seen over" in n for n in s.notes)
    assert s.ci_low <= 0.4 <= s.ci_high
    assert fit_stem(partial(0.33), FitParams()).status == "warning"


def test_completing_partial_stems_still_starts_below_60_percent():
    from forest_inventory_pipeline.traits.dbh import robust_fit

    seen = []
    real = robust_fit._fit_window

    def spy(points, params, *a, **kw):
        seen.append(params.band_half_width)
        return real(points, params, *a, **kw)

    robust_fit._fit_window = spy
    try:
        robust_fit.fit_stem(partial(0.5), replace(FitParams(), complete_partial_stems=True))
    finally:
        robust_fit._fit_window = real
    assert len(set(seen)) > 1  # taller windows were tried
