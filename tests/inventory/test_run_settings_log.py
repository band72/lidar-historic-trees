"""The segmentation settings are logged at the start of each run."""

import logging

from forest_inventory_pipeline import inventory as inv
from forest_inventory_pipeline.traits.dbh.robust_fit import FitParams


def _capture(caplog, *args):
    with caplog.at_level(logging.INFO):
        inv.log_run_settings(*args)
    return "\n".join(r.getMessage() for r in caplog.records)


def test_logs_slice_k_beta_and_voxel(caplog):
    text = _capture(
        caplog, inv.GroundParams(), inv.SegmentParams(min_z=0.9, max_z=3.0), FitParams()
    )
    assert "height slice 0.9-3 m" in text
    assert "k=150" in text and "beta=0.5" in text and "voxel=0.15" in text
    assert "changed from defaults" not in text


def test_lists_only_non_default_ground_and_fit_settings(caplog):
    text = _capture(
        caplog, inv.GroundParams(), inv.SegmentParams(), FitParams(min_surface_density=300.0)
    )
    assert "fit settings changed from defaults: min_surface_density=300.0" in text
    assert "ground settings changed" not in text


def test_open_ended_slice(caplog):
    assert "height slice 1-none m" in _capture(
        caplog, inv.GroundParams(), inv.SegmentParams(max_z=None)
    )
