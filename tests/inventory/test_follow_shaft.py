"""A rejected cluster is a tree after all when its shaft goes on up into a crown (follow_shaft)."""

from dataclasses import replace

import numpy as np
import pytest

from forest_inventory_pipeline import inventory as inv
from forest_inventory_pipeline.errors import ParameterError
from forest_inventory_pipeline.records import TreeRecord
from forest_inventory_pipeline.stem_fitting import fit_trees
from forest_inventory_pipeline.structures import OverheadIndex
from forest_inventory_pipeline.traits.dbh.robust_fit import FitParams

FIT = FitParams()
OFF = FitParams(follow_shaft=False)


def shaft(rng, r=0.11, low=0.9, high=8.0, per_m2=420.0, filled=False):
    """The surface of a trunk (or a filled column) with ``per_m2`` points per square metre."""
    n = int(per_m2 * 2 * np.pi * r * (high - low))
    a, z = rng.uniform(0, 2 * np.pi, n), rng.uniform(low, high, n)
    d = r * np.sqrt(rng.uniform(0, 1, n)) if filled else np.full(n, r)
    return np.c_[d * np.cos(a), d * np.sin(a), z] + rng.normal(0, 0.004, (n, 3))


def crown(rng, n=20000, low=6.0):
    p = rng.normal(0, 1, (n, 3))
    p *= 2.0 * rng.uniform(0, 1, (n, 1)) ** (1 / 3) / np.linalg.norm(p, axis=1)[:, None]
    return p + [0, 0, low + 2.0]


def fit_one(scene, fit=FIT, cluster=None):
    """The record of the object at the origin; ``cluster`` is what the clustering kept of it."""
    rng = np.random.default_rng(9)
    ground = np.c_[rng.uniform(-5, 5, (6000, 2)), rng.normal(0, 0.005, 6000)]
    if cluster is None:
        cluster = scene[(scene[:, 2] > 1.0) & (scene[:, 2] < 4.0)]
    return fit_trees({3: cluster}, ground, fit, overhead=OverheadIndex(scene), workers=1)[0]


def test_a_sparse_trunk_with_a_crown_is_found_as_a_warning():
    rng = np.random.default_rng(1)
    scene = np.vstack([shaft(rng), crown(rng)])
    before = fit_one(scene, OFF)
    assert not before.fitted and "points per m^2" in before.message
    r = fit_one(scene)
    assert r.status == "warning" and r.dbh == pytest.approx(0.22, abs=0.01)
    assert r.extra["shaft_followed"] == "yes" and inv.is_recovered(r)
    assert "rejected at first: not trunk-like" in r.message and "points per m^2" in r.message


def test_a_trunk_whose_cluster_was_cut_off_low_is_found():
    rng = np.random.default_rng(2)
    scene = np.vstack([shaft(rng, r=0.13, per_m2=1500.0), crown(rng)])
    cluster = scene[(scene[:, 2] > 1.0) & (scene[:, 2] < 2.0)]
    assert "only reaches" in fit_one(scene, OFF, cluster).message
    r = fit_one(scene, cluster=cluster)
    assert r.fitted and r.dbh == pytest.approx(0.26, abs=0.01)


@pytest.mark.parametrize(
    "what, parts",
    [
        ("a bin under a tree", lambda g: [shaft(g, r=0.2, high=1.8, per_m2=1500.0), crown(g, low=4.0)]),
        ("a pole without a crown", lambda g: [shaft(g, r=0.12, high=9.0)]),
        ("a filled column of leaves", lambda g: [shaft(g, r=0.2, per_m2=2500.0, filled=True), crown(g)]),
        ("a shaft in dense leaves", lambda g: [shaft(g), shaft(g, r=0.3, per_m2=2500.0, filled=True), crown(g)]),
    ],
)
def test_other_objects_stay_rejected(what, parts):
    scene = np.vstack(parts(np.random.default_rng(3)))
    assert not fit_one(scene).fitted, what


def test_a_sparse_post_under_a_roof_stays_rejected():
    rng = np.random.default_rng(4)
    roof = np.c_[rng.uniform(-2.5, 2.5, (60000, 2)), rng.normal(3.4, 0.005, 60000)]
    scene = np.vstack([shaft(rng, r=0.12, high=3.4), roof])
    r = fit_one(scene)
    assert not r.fitted and "shaft_followed" not in r.extra


def test_a_tree_that_fits_anyway_does_not_change():
    rng = np.random.default_rng(5)
    scene = np.vstack([shaft(rng, r=0.15, per_m2=2500.0), crown(rng)])
    on, off = fit_one(scene), fit_one(scene, OFF)
    assert on.fitted and "shaft_followed" not in on.extra
    assert (on.dbh, on.ci_low, on.ci_high, on.message) == (off.dbh, off.ci_low, off.ci_high, off.message)


def test_it_does_nothing_without_the_scan_above_or_without_the_checks():
    rng = np.random.default_rng(1)
    scene = np.vstack([shaft(rng), crown(rng)])
    ground = np.c_[rng.uniform(-5, 5, (3000, 2)), np.zeros(3000)]
    cluster = scene[(scene[:, 2] > 1.0) & (scene[:, 2] < 4.0)]
    assert not fit_trees({3: cluster}, ground, FIT, workers=1)[0].fitted
    r = fit_one(scene, replace(FIT, reject_non_stems=False))
    assert r.fitted and "shaft_followed" not in r.extra


def test_a_normal_fit_wins_over_a_followed_one_of_the_same_tree():
    def rec(tid, x, n, extra):
        return TreeRecord(tree_id=tid, status="ok", x=x, y=0.0, ground_z=0.0, breast_height=1.3,
                          bh_elevation=1.3, n_points=n, n_band_points=n, dbh=0.3,
                          inlier_ratio=0.9, extra=extra)

    kept = inv.dedupe_stems([rec(1, 0.0, 100, {}), rec(2, 0.2, 900, {"shaft_followed": "yes"})])
    assert [r.tree_id for r in kept] == [1]


def test_the_setting_is_on_by_default_and_checked():
    assert FitParams().follow_shaft is True
    with pytest.raises(ParameterError, match="follow_shaft"):
        FitParams(follow_shaft="yes")


def test_a_trunk_deep_in_a_shrub_is_found():
    rng = np.random.default_rng(6)
    a, d = rng.uniform(0, 2 * np.pi, 16000), rng.uniform(0.2, 0.9, 16000)
    shrub = np.c_[d * np.cos(a), d * np.sin(a), rng.uniform(0.9, 1.7, 16000)]
    scene = np.vstack([shaft(rng, r=0.15, per_m2=2500.0), shrub, crown(rng)])
    assert not fit_one(scene, OFF).fitted
    r = fit_one(scene)
    assert r.fitted and r.inlier_ratio < 0.5 and r.dbh == pytest.approx(0.30, abs=0.01)


def flat_layer(rng, height=3.4, n=60000):
    return np.c_[rng.uniform(-2.5, 2.5, (n, 2)), rng.normal(height, 0.005, n)]


def test_a_trunk_that_goes_on_above_a_flat_layer_is_no_roof_post():
    rng = np.random.default_rng(7)
    layer = flat_layer(rng)
    layer = layer[np.hypot(layer[:, 0], layer[:, 1]) > 0.3]
    scene = np.vstack([shaft(rng, r=0.15, per_m2=2500.0), layer, crown(rng)])
    assert "under a roof" in fit_one(scene, OFF).message
    r = fit_one(scene)
    assert r.status == "warning" and r.dbh == pytest.approx(0.30, abs=0.01)
    assert r.extra["shaft_followed"] == "yes" and "under a roof" in r.message


@pytest.mark.parametrize("over", ["nothing", "a crown"])
def test_a_post_that_ends_at_its_roof_stays_rejected(over):
    rng = np.random.default_rng(8)
    parts = [shaft(rng, r=0.12, high=3.4, per_m2=2500.0), flat_layer(rng)]
    scene = np.vstack(parts + ([crown(rng, 60000, low=3.6)] if over == "a crown" else []))
    r = fit_one(scene)
    assert not r.fitted and "under a roof" in r.message



def in_a_shrub_under_a_crown(rng, r, branches):
    """A thin shaft in a shrub, its top wrapped by a wide crown, with or without branches."""
    a, d = rng.uniform(0, 2 * np.pi, 3000), rng.uniform(0.15, 0.8, 3000)
    shrub = np.c_[d * np.cos(a), d * np.sin(a), rng.uniform(0.9, 1.6, 3000)]
    parts = [shaft(rng, r=r, high=6.0, per_m2=2500.0), shrub, crown(rng, 60000, low=4.6)]
    if branches:
        for b, z in zip(rng.uniform(0, 2 * np.pi, 14), np.linspace(1.9, 5.0, 14)):
            out = rng.uniform(r, r + 0.65, (400, 1)) * [np.cos(b), np.sin(b)]
            parts.append(np.c_[out, rng.normal(z, 0.03, 400)])
    return np.vstack(parts)


@pytest.mark.parametrize(
    "r, branches, found",
    [
        (0.07, True, True),  # a young tree
        (0.07, False, False),  # a sign post: no branches of its own
        (0.05, True, False),  # a lamp deep in a crown and a sapling look the same: left as it is
    ],
)
def test_thin_stems_need_branches_and_12_cm(r, branches, found):
    scene = in_a_shrub_under_a_crown(np.random.default_rng(10), r, branches)
    assert not fit_one(scene, OFF).fitted
    assert fit_one(scene).fitted == found
