"""Rain filter: rejected clusters get a second try without their limb points (rain.py)."""

from dataclasses import replace as dc_replace
from pathlib import Path

import numpy as np
import pytest

from forest_inventory_pipeline import inventory as inv
from forest_inventory_pipeline import rain, tiling
from forest_inventory_pipeline.errors import ParameterError
from forest_inventory_pipeline.records import TreeRecord
from forest_inventory_pipeline.synthetic import make_plot
from forest_inventory_pipeline.traits.dbh.robust_fit import FitParams

DATA = Path(__file__).parents[1] / "data"
RAIN = FitParams(rain_retry=True)


def trunk(rng, r=0.15, lean=0.0, gap=None, n=26000):
    """A trunk 0.9-4 m high, scanned all round, optionally leaning or with a height gap."""
    z, t = rng.uniform(0.9, 4.0, n), rng.uniform(0, 2 * np.pi, n)
    p = np.c_[r * np.cos(t) + np.tan(np.radians(lean)) * (z - 0.9), r * np.sin(t), z]
    if gap:
        p = p[(z < gap[0]) | (z > gap[1])]
    return p + rng.normal(0, 0.003, p.shape)


def limbs(rng, angle, heights, r=0.15, length=1.2, n=2500):
    """Straight limbs 6 cm thick leaving the trunk at ``angle`` degrees above horizontal."""
    out = []
    a = np.radians(angle)
    for i, h in enumerate(heights):
        az = i * 2.4
        axis = np.array([np.cos(a) * np.cos(az), np.cos(a) * np.sin(az), np.sin(a)])
        side = np.array([-np.sin(az), np.cos(az), 0.0])
        up = np.cross(axis, side)
        s, t = rng.uniform(0.0, length, n), rng.uniform(0, 2 * np.pi, n)
        start = np.array([r * np.cos(az), r * np.sin(az), h])
        out.append(start + s[:, None] * axis
                   + 0.03 * (np.cos(t)[:, None] * side + np.sin(t)[:, None] * up))
    p = np.vstack(out)
    return p[p[:, 2] < 4.0]


def limb_covered(seed=0):
    """A 30 cm trunk that the fit rejects because of its many low limbs."""
    rng = np.random.default_rng(seed)
    return np.vstack([trunk(rng), limbs(rng, 25, np.linspace(1.0, 2.9, 14), n=5000)])


def flat_ground(seed=1):
    rng = np.random.default_rng(seed)
    return np.c_[rng.uniform(-6, 6, (8000, 2)), rng.normal(0, 0.005, 8000)]


# --- the filter itself


@pytest.mark.parametrize("angle, removed", [(30, 0.7), (45, 0.6)])
def test_limbs_are_removed_and_the_trunk_stays(angle, removed):
    rng = np.random.default_rng(3)
    t, b = trunk(rng), limbs(rng, angle, [1.2, 1.7, 2.2, 2.7])
    keep = rain.trunk_points(np.vstack([t, b]), 65.0)
    assert keep[: len(t)].mean() > 0.95
    far = np.hypot(b[:, 0], b[:, 1]) > 0.25  # clear of the trunk
    assert (~keep[len(t):])[far].mean() > removed


def test_a_higher_cutoff_removes_steeper_limbs():
    rng = np.random.default_rng(3)
    t, b = trunk(rng), limbs(rng, 60, [1.2, 1.7, 2.2, 2.7])
    far = np.hypot(b[:, 0], b[:, 1]) > 0.25
    removed = [
        (~rain.trunk_points(np.vstack([t, b]), c)[len(t):])[far].mean() for c in (50.0, 65.0, 80.0)
    ]
    assert removed[0] < 0.2 and removed[0] < removed[1] < removed[2] and removed[2] > 0.8


@pytest.mark.parametrize("lean, gap", [(0, (1.8, 2.05)), (20, None), (20, (1.8, 2.05))])
def test_leaning_trunks_and_trunks_with_a_scan_gap_are_kept(lean, gap):
    p = trunk(np.random.default_rng(4), lean=lean, gap=gap)
    assert rain.trunk_points(p, 65.0).mean() > 0.93


def test_point_order_does_not_matter():
    p = limb_covered()
    order = np.random.default_rng(0).permutation(len(p))
    keep = rain.trunk_points(p, 65.0)
    shuffled = rain.trunk_points(p[order], 65.0)
    assert np.mean(keep[order] == shuffled) > 0.98
    assert np.array_equal(keep, rain.trunk_points(p, 65.0))


# --- settings


def test_off_by_default_and_the_cutoff_is_validated():
    assert FitParams().rain_retry is False and FitParams().rain_cutoff_deg == 65.0
    for bad in (44.0, 81.0):
        with pytest.raises(ParameterError, match="rain_cutoff_deg"):
            FitParams(rain_cutoff_deg=bad)
    with pytest.raises(ParameterError, match="rain_retry"):
        FitParams(rain_retry="yes")


def test_warns_when_the_cutoff_removes_allowed_leaning_trunks():
    seg = inv.SegmentParams()
    assert not inv.check_fit_settings(RAIN, seg)
    steep = FitParams(rain_retry=True, rain_cutoff_deg=70.0)  # trunks may lean 22.5 degrees
    assert any("leaning" in w for w in inv.check_fit_settings(steep, seg))
    assert not inv.check_fit_settings(dc_replace(steep, rain_retry=False), seg)


# --- the retry


def test_a_limb_covered_trunk_is_recovered_as_a_warning():
    trees, ground = {1: limb_covered()}, flat_ground()
    before = inv.fit_trees(trees, ground, FitParams())[0]
    assert not before.fitted and "not trunk-like" in before.message
    r = inv.fit_trees(trees, ground, RAIN)[0]
    assert r.status == "warning"
    assert r.dbh == pytest.approx(0.30, abs=0.015)
    assert np.hypot(r.x, r.y) < 0.02
    assert r.extra["rain_filtered"] == "yes"
    assert before.message in r.message and "65" in r.message and "%" in r.message


def test_the_cutoff_setting_is_used():
    fit = FitParams(rain_retry=True, rain_cutoff_deg=80.0)
    r = inv.fit_trees({1: limb_covered()}, flat_ground(), fit)[0]
    assert "80" in r.message


def test_a_failed_retry_keeps_the_original_reason():
    rng = np.random.default_rng(0)
    shrub = {1: np.c_[rng.normal(0, 0.4, (20000, 2)), rng.uniform(1, 4, 20000)]}
    before = inv.fit_trees(shrub, flat_ground(), FitParams())[0]
    after = inv.fit_trees(shrub, flat_ground(), RAIN)[0]
    assert not after.fitted and after.message == before.message
    assert "rain_filtered" not in after.extra


def test_one_sided_recoveries_are_not_accepted():
    p = limb_covered()
    half = np.hypot(p[:, 0], p[:, 1]) > 0.2
    seen = half | (np.abs(np.arctan2(p[:, 1], p[:, 0])) < np.radians(60))  # a third of the trunk
    r = inv.fit_trees({1: p[seen]}, flat_ground(), RAIN)[0]
    assert not r.fitted or r.arc_coverage >= RAIN.one_sided_arc


def test_too_few_points_at_breast_height_gets_no_retry(monkeypatch):
    calls = []
    monkeypatch.setattr(rain, "trunk_points", lambda *a: calls.append(1))
    p = limb_covered()
    r = inv.fit_trees({1: p[p[:, 2] > 1.7]}, flat_ground(), RAIN)[0]
    assert "breast-height band" in r.message and not calls


def test_a_stem_split_off_a_cluster_gets_the_second_try_too():
    """Two touching trees in one cluster: the limb-covered one is the split-off part."""
    rng = np.random.default_rng(5)
    clean = trunk(rng, n=250000) + [6.0, 0.0, 0.0]
    trees, ground = {1: np.vstack([clean, limb_covered()])}, flat_ground() * [2, 1, 1]
    assert [round(r.x) for r in inv.fit_trees(trees, ground, FitParams()) if r.fitted] == [6]
    got = {round(r.x): r for r in inv.fit_trees(trees, ground, RAIN) if r.fitted}
    assert set(got) == {0, 6} and got[0].extra["rain_filtered"] == "yes"


def test_result_does_not_depend_on_the_number_of_threads():
    trees = {i: limb_covered(i) + [5.0 * (i % 2), 5.0 * (i // 2), 0] for i in range(4)}
    a, b = (inv.fit_trees(trees, flat_ground(), RAIN, workers=w) for w in (1, 4))
    assert [(r.x, r.y, r.dbh, r.message) for r in a] == [(r.x, r.y, r.dbh, r.message) for r in b]
    assert sum(r.fitted for r in a) >= 3


def _rec(tid, x, dbh=0.3, n=100, rained=False):
    return TreeRecord(tree_id=tid, status="warning" if rained else "ok", x=x, y=0.0, ground_z=0.0,
                      breast_height=1.3, bh_elevation=1.3, n_points=n, n_band_points=n, dbh=dbh,
                      inlier_ratio=0.9, extra={"rain_filtered": "yes"} if rained else {})


def test_a_normal_tree_wins_over_an_overlapping_recovered_one():
    recs = [_rec(1, 0.0, n=100), _rec(2, 0.25, n=9000, rained=True), _rec(3, 5.0, rained=True)]
    assert [r.tree_id for r in inv.dedupe_stems(recs)] == [1, 3]


def test_a_normal_tree_of_the_next_tile_wins_over_a_recovered_one():
    left, right = tiling.plan_tiles((0.0, 0.0, 40.0, 20.0), 20.0, 5.0)
    results = [(left, [_rec(1, 19.95, n=9000, rained=True)]), (right, [_rec(1, 19.98)])]
    kept = tiling.assemble(results)
    assert len(kept) == 1 and "rain_filtered" not in kept[0].extra


# --- real scans and synthetic plots


def _records(points, classification, *fits):
    """Records for each of the settings, all from the same clusters."""
    gp, sp = inv.GroundParams(), inv.SegmentParams()
    ground, non_ground = inv.segment_ground(points, gp, classification)
    normalized = inv.normalize_heights(ground, non_ground, gp)
    trees = inv.group_trees(*inv.segment_trees(normalized, sp), sp.min_tree_points)
    overhead = inv.OverheadIndex(normalized, non_ground[:, 2])
    return [inv.fit_trees(trees, ground, f, gp, overhead=overhead) for f in fits]


@pytest.mark.parametrize("cloud", ["tree_rows_2022-03-08.laz", "synthetic"])
def test_trees_that_fit_already_do_not_change(cloud):
    if cloud == "synthetic":
        xyz, cls = make_plot(n_trees=8, seed=4).points, None
    else:
        pytest.importorskip("laspy")
        c = inv.load_cloud(DATA / cloud)
        xyz, cls = c.xyz, c.classification

    def normal(recs):
        return [(r.x, r.y, r.dbh, r.ci_low, r.ci_high, r.status, r.message) for r in recs
                if r.fitted and "rain_filtered" not in r.extra]

    before, after = (normal(r) for r in _records(xyz, cls, FitParams(), RAIN))
    assert len(before) >= 8 and after == before


def test_shed_posts_stay_rejected():
    pytest.importorskip("laspy")
    c = inv.load_cloud(DATA / "shed_row_2022-03-08.laz")
    assert not any(r.fitted for r in _records(c.xyz, c.classification, RAIN)[0])
