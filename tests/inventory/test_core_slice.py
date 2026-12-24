"""The 2D core search runs on the lower trunk only; the stem above must still follow it."""

import numpy as np

from forest_inventory_pipeline import inventory as inv
from forest_inventory_pipeline.cluster import proj_and_cluster as pc
from forest_inventory_pipeline.synthetic import make_plot
from forest_inventory_pipeline.traits.dbh.robust_fit import FitParams


def test_upper_points_take_the_label_of_the_stem_below():
    pts = np.array([[0, 0, 1.5], [0, 0, 2.0], [5, 0, 1.5], [5, 0, 2.0],   # lower slice, two stems
                    [0.1, 0, 3.0], [5.2, 0, 3.5],                          # above, near each
                    [20, 20, 3.0]])                                        # above, nothing below
    instance = np.array([0, 0, 1, 1, 1, 0, 7])  # the 3D ascent sent both upper points astray
    lower = (pts[:, 2] >= pc.CORE_Z_MIN) & (pts[:, 2] <= pc.CORE_Z_MAX)
    out = pc._carry_labels_up(pts, instance, lower)
    assert out.tolist() == [0, 0, 1, 1, 0, 1, 7]  # far point keeps its own label


def test_every_stem_keeps_its_full_height_in_the_synthetic_plot():
    """10 stems used to be cut at 2.2 m and rejected as 'only reaches 2.2 m' (self-test 6/10)."""
    plot = make_plot(n_trees=10, seed=0)
    gp, sp, fp = inv.GroundParams(), inv.SegmentParams(), FitParams()
    ground, non_ground = inv.segment_ground(plot.points, gp)
    norm = inv.normalize_heights(ground, non_ground, gp)
    pts, labels = inv.segment_trees(norm, sp)
    recs = inv.fit_trees(inv.group_trees(pts, labels, sp.min_tree_points), ground, fp, gp)
    assert sum(r.fitted for r in recs) == 10
    assert not any("only reaches" in r.message for r in recs)
