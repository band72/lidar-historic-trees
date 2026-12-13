import numpy as np

from forest_inventory_pipeline.app.splats import compute_gaussian_splats, plot_tree_splats_3d
from forest_inventory_pipeline.app.styles import DisplayUnits
from forest_inventory_pipeline.records import TreeRecord


def test_compute_gaussian_splats_and_plot():
    rng = np.random.default_rng(0)
    pts = np.c_[rng.normal(0, 0.02, 40), rng.normal(0, 0.02, 40), rng.uniform(1.0, 2.0, 40)]
    splats = compute_gaussian_splats(pts, voxel_size=0.2, min_points=3)
    assert len(splats) >= 1
    mu, radii, rot = splats[0]
    assert mu.shape == (3,) and radii.shape == (3,) and rot.shape == (3, 3)

    rec = TreeRecord(
        tree_id=1, status="ok", x=0.0, y=0.0, ground_z=0.0, breast_height=1.3,
        bh_elevation=1.3, n_points=40, n_band_points=20, dbh=0.20, points=pts,
    )
    fig = plot_tree_splats_3d(rec, DisplayUnits("m"))
    assert len(fig.data) == 2
