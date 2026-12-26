"""Lamp posts, pieces of walls, and the ground level at a trunk with a root flare."""

import numpy as np
import pytest
from scipy.spatial import cKDTree

from forest_inventory_pipeline import inventory as inv
from forest_inventory_pipeline.structures import OverheadIndex
from forest_inventory_pipeline.traits.dbh.robust_fit import FitParams


def _shaft(rng, r, top, n=30000):
    t = rng.uniform(0, 2 * np.pi, n)
    return np.c_[r * np.cos(t), r * np.sin(t), rng.uniform(0, top, n)]


def _canopy(rng, x, lo, hi, n=20000, spread=1.4):
    """Leaves of a neighbouring tree."""
    return np.c_[rng.normal(x, spread / 2, n), rng.normal(0, spread / 2, n), rng.uniform(lo, hi, n)]


def _fit(points, scene, **fit):
    rng = np.random.default_rng(1)
    ground = np.c_[rng.uniform(-6, 6, (6000, 2)), np.zeros(6000)]
    return inv.fit_trees({1: points}, ground, FitParams(**fit), overhead=OverheadIndex(scene))[0]


def test_lamp_post_between_street_trees_is_rejected():
    rng = np.random.default_rng(0)
    post = _shaft(rng, 0.055, 6.0)
    scene = np.vstack([post, _canopy(rng, 2.8, 3.0, 10.0)])
    r = _fit(post, scene)
    assert r.status == "failed" and "a post, not a trunk" in r.message
    assert _fit(post, scene, reject_posts=False).fitted


def test_lamp_post_in_the_outer_leaves_of_a_crown_is_rejected():
    rng = np.random.default_rng(0)
    post = _shaft(rng, 0.055, 4.6, 6000)
    stray = np.c_[rng.uniform(0.25, 0.45, 40), rng.uniform(-0.3, 0.3, 40), rng.uniform(1.6, 4.4, 40)]
    scene = np.vstack([post, stray, _canopy(rng, 2.8, 3.0, 10.0)])
    r = _fit(post, scene)
    assert r.status == "failed" and "a post, not a trunk" in r.message


def test_thin_tree_fading_into_its_crown_is_kept():
    rng = np.random.default_rng(0)
    trunk = _shaft(rng, 0.07, 7.0)
    keep = rng.random(len(trunk)) < np.clip(1.6 - trunk[:, 2] / 4.5, 0.02, 1)
    crown = _canopy(rng, 0.0, 4.0, 9.0)
    r = _fit(trunk[keep], np.vstack([trunk[keep], crown, _canopy(rng, 2.8, 3.0, 10.0)]))
    assert r.fitted, r.message


def test_small_tree_with_a_high_crown_that_ends_with_its_trunk_is_kept():
    rng = np.random.default_rng(0)
    trunk = _shaft(rng, 0.08, 6.2)
    crown = _canopy(rng, 0.0, 3.6, 6.2)
    r = _fit(trunk, np.vstack([trunk, crown, _canopy(rng, 2.8, 3.0, 10.0)]))
    assert r.fitted, r.message


def test_palm_sized_shaft_is_not_called_a_post():
    rng = np.random.default_rng(0)
    palm = _shaft(rng, 0.15, 7.0)
    r = _fit(palm, np.vstack([palm, _canopy(rng, 2.8, 3.0, 10.0)]))
    assert r.fitted and "a post, not a trunk" not in r.message


def test_post_is_only_rejected_where_the_scanner_saw_higher():
    rng = np.random.default_rng(0)
    post = _shaft(rng, 0.055, 6.0)
    assert not OverheadIndex(post).bare_post(0.0, 0.0, 0.055).is_post()


def test_wall_plane_is_found_and_a_trunk_beside_a_wall_is_not_part_of_it():
    rng = np.random.default_rng(0)
    wall = np.c_[rng.uniform(-3, 3, 40000), rng.normal(0, 0.004, 40000), rng.uniform(0, 5, 40000)]
    share, length = OverheadIndex(wall).wall(0.0, 0.2, 0.2)
    assert share > 0.9 and length > 2.0
    trunk = _shaft(rng, 0.2, 5.0)
    beside = np.vstack([trunk, wall + [0, 0.9, 0]])
    share, length = OverheadIndex(beside).wall(0.0, 0.0, 0.2)
    assert share < 0.35 or length < 1.1


@pytest.mark.parametrize("slope", [0.0, 0.15])
def test_breast_height_is_taken_from_the_ground_around_a_flared_trunk(slope):
    rng = np.random.default_rng(0)
    level = 0.04  # the taper: 4 cm of radius per metre
    n = 60000
    z = rng.uniform(0.0, 4.0, n)
    r = 0.30 - level * (z - 1.3) + rng.normal(0, 0.002, n)
    t = rng.uniform(0, 2 * np.pi, n)
    trunk = np.c_[r * np.cos(t), r * np.sin(t), z]
    xy = rng.uniform(-6, 6, (40000, 2))
    d = np.hypot(*xy.T)
    flare = np.clip((0.55 - d) * 0.7, 0, 0.15)  # root flare, counted as ground
    ground = np.c_[xy, slope * xy[:, 0] + flare][d > 0.33]
    tree = cKDTree(ground[:, :2])
    assert inv.ring_ground_level(ground, tree, 0, 0, 0.3) == pytest.approx(0.0, abs=0.01)
    lifted = inv.interpolate_ground_z(ground, np.array([[0.0, 0.0]]), k=5)[0]
    assert lifted > 0.08
    normalized = trunk - [0, 0, lifted]
    new = inv.fit_trees({1: normalized}, ground, FitParams())[0]
    old = inv.fit_trees({1: normalized}, ground, FitParams(trunk_ground_ring=False))[0]
    assert new.ground_z == pytest.approx(0.0, abs=0.01)
    assert abs(new.dbh - 0.60) < 0.004 < abs(old.dbh - 0.60)


def test_ground_seen_on_one_side_only_is_not_used():
    rng = np.random.default_rng(0)
    g = np.c_[rng.uniform(0, 3, 3000), rng.uniform(-0.5, 0.5, 3000), np.zeros(3000)]
    assert np.isnan(inv.ring_ground_level(g, cKDTree(g[:, :2]), 0, 0, 0.2))
