"""DBH estimated from the crown (allometry.py)."""

import math

import numpy as np
import pytest

from forest_inventory_pipeline import allometry


def disc(cx, cy, r, z=8.0, n=4000, seed=0):
    rng = np.random.default_rng(seed)
    a, d = rng.uniform(0, 2 * np.pi, n), r * np.sqrt(rng.uniform(0, 1, n))
    return np.column_stack([cx + d * np.cos(a), cy + d * np.sin(a), np.full(n, z)])


def test_published_equation_and_range():
    e = allometry.estimate(20.0, 8.0)  # 0.557 * 160^0.809 cm
    assert e.dbh == pytest.approx(0.339, abs=0.001)
    assert e.low / e.dbh == pytest.approx(math.exp(-1.96 * 0.45), rel=1e-3)
    assert e.high / e.dbh == pytest.approx(math.exp(1.96 * 0.45), rel=1e-3)


@pytest.mark.parametrize("h,cd", [(math.nan, 5), (10, math.nan), (1.0, 5), (10, 0)])
def test_no_estimate_without_a_usable_crown(h, cd):
    assert allometry.estimate(h, cd) is None


def test_footprint_of_a_separated_crown():
    assert allometry.footprint_diameter(disc(3e5, 3e6, 4.0)) == pytest.approx(8.0, rel=0.03)
    assert math.isnan(allometry.footprint_diameter(np.zeros((2, 3))))
    assert math.isnan(allometry.footprint_diameter(np.column_stack([np.arange(9.0)] * 3)))


def test_spread_stops_at_a_gap_and_at_the_neighbour():
    crown = disc(0, 0, 3.0)
    assert allometry.crown_spread(crown, 0, 0) == pytest.approx(6.0, rel=0.1)
    apart = np.vstack([crown, disc(8, 0, 3.0)])  # 2 m of sky between them
    assert allometry.crown_spread(apart, 0, 0) == pytest.approx(6.0, rel=0.1)
    closed = disc(0, 0, 10.0, n=20000)
    ring = np.array([[6 * math.cos(a), 6 * math.sin(a)] for a in np.arange(8) * math.pi / 4])
    assert allometry.crown_spread(closed, 0, 0, ring) == pytest.approx(6.0, rel=0.12)


def test_no_points_no_spread():
    assert math.isnan(allometry.crown_spread(np.empty((0, 3)), 0, 0))
