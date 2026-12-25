"""
Regression test on REAL mobile-lidar data: eight trees from the 2022-03-08 Ouster drive
(segment 360-480 s, KISS-ICP registered, see docs/real_data/), cropped to 12 x 20 m and the
lowest 5.5 m.

Synthetic plots did not notice when a change to the cluster core search (v0.1.16-v0.1.22) lost
two of these trunks. Each tree below was checked in side and top view. Two more objects in the
crop are left out because they may be a pole and a cut stem; no tape DBH exists, so the
diameters only guard against changes.
"""

from pathlib import Path

import numpy as np
import pytest

from forest_inventory_pipeline import inventory as inv
from forest_inventory_pipeline.traits.dbh.robust_fit import FitParams

LAZ = Path(__file__).parents[1] / "data" / "tree_rows_2022-03-08.laz"

#: (x, y, DBH cm) as measured by the default settings (local KISS-ICP frame)
TREES = [
    (69.59, 28.34, 33.0),
    (69.75, 26.82, 12.2),
    (69.84, 21.03, 37.4),
    (71.29, 30.50, 15.4),
    (71.39, 22.71, 31.3),
    (72.92, 23.96, 13.7),
    (73.23, 25.85, 34.4),  # lost by the lower-trunk core search
    (76.15, 15.11, 18.8),  # lost by the lower-trunk core search
]


@pytest.fixture(scope="module")
def fitted():
    pytest.importorskip("laspy")
    cloud = inv.load_cloud(LAZ)
    gp, sp = inv.GroundParams(), inv.SegmentParams()
    ground, non_ground = inv.segment_ground(cloud.xyz, gp, cloud.classification)
    normalized = inv.normalize_heights(ground, non_ground, gp)
    pts, labels = inv.segment_trees(normalized, sp)
    trees = inv.group_trees(pts, labels, sp.min_tree_points)
    overhead = inv.OverheadIndex(normalized, non_ground[:, 2])
    return [r for r in inv.fit_trees(trees, ground, FitParams(), gp, overhead=overhead) if r.fitted]


def test_every_tree_is_found(fitted):
    xy = np.array([[r.x, r.y] for r in fitted])
    missing = [(x, y) for x, y, _ in TREES if np.hypot(*(xy - [x, y]).T).min() > 0.25]
    assert not missing, f"real trees no longer measured: {missing}"


def test_diameters_unchanged(fitted):
    xy = np.array([[r.x, r.y] for r in fitted])
    changed = []
    for x, y, dbh_cm in TREES:
        r = fitted[int(np.argmin(np.hypot(*(xy - [x, y]).T)))]
        if abs(r.dbh * 100 - dbh_cm) > 2.0:
            changed.append((x, y, dbh_cm, round(r.dbh * 100, 1)))
    assert not changed, f"diameter moved by more than 2 cm (x, y, was, now): {changed}"


def test_no_extra_detections(fitted):
    """The eight trees plus the two unclear objects."""
    assert len(fitted) <= 10, [(round(r.x, 2), round(r.y, 2), round(r.dbh * 100)) for r in fitted]
