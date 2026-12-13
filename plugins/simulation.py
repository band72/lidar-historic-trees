"""
Simulation plugin for troubleshooting LiDAR scanning and tree detection.

Provides:
1. A ``simulation`` PointCloudReader (``@register_reader``) for ``.sim`` scenario files.
2. A standalone troubleshooting runner (``python plugins/simulation.py``) that simulates
   a synthetic forest plot (including leaning stems, root flare, and one-sided occlusion),
   runs the full detection pipeline, and reports recall, false positives, and DBH RMSE.
"""

from __future__ import annotations

import json
from pathlib import Path

import numpy as np

from forest_inventory_pipeline import inventory as inv
from forest_inventory_pipeline.plugins import PointCloudData, Reader, register_reader
from forest_inventory_pipeline.synthetic import make_plot
from forest_inventory_pipeline.traits.dbh.robust_fit import FitParams


def simulate_historic_plot(
    n_trees: int = 12,
    seed: int = 42,
    include_root_flare: bool = True,
    include_one_sided: bool = True,
) -> tuple[np.ndarray, list[dict]]:
    """Generate a synthetic LiDAR plot with optional historic-tree edge cases."""
    plot = make_plot(n_trees=n_trees, seed=seed)
    pts = [plot.points]
    truth = list(plot.truth)
    rng = np.random.default_rng(seed + 100)

    if include_root_flare:
        # Add a flared historic tree at (22.0, 22.0) with true upper DBH = 0.60 m (r=0.30)
        z = rng.uniform(0.0, 4.0, 6000)
        r = np.where(z < 1.2, 0.50, 0.30)
        t = rng.uniform(0, 2 * np.pi, len(z))
        flare_pts = np.c_[22.0 + r * np.cos(t), 22.0 + r * np.sin(t), z]
        pts.append(flare_pts)
        truth.append({"x": 22.0, "y": 22.0, "dbh": 0.60, "ground_z": 0.0})

    if include_one_sided:
        # Add a one-sided occluded trunk at (24.0, 8.0) seen over 120 deg, DBH = 0.40 m
        z = rng.uniform(0.0, 4.0, 3500)
        t = rng.uniform(0, np.deg2rad(120), len(z))
        occ_pts = np.c_[24.0 + 0.20 * np.cos(t), 8.0 + 0.20 * np.sin(t), z]
        pts.append(occ_pts)
        truth.append({"x": 24.0, "y": 8.0, "dbh": 0.40, "ground_z": 0.0})

    return np.vstack(pts), truth


@register_reader
class SimulationReader(Reader):
    name = "simulation"
    extensions = (".sim",)
    description = "Synthetic LiDAR forest plot generator for troubleshooting detection"

    def read(self, path: Path, **options) -> PointCloudData:
        cfg = json.loads(path.read_text(encoding="utf-8")) if path.exists() else {}
        xyz, _ = simulate_historic_plot(
            n_trees=int(cfg.get("n_trees", 12)),
            seed=int(cfg.get("seed", 42)),
            include_root_flare=bool(cfg.get("include_root_flare", True)),
            include_one_sided=bool(cfg.get("include_one_sided", True)),
        )
        return PointCloudData(xyz=xyz, units="m")


def run_troubleshooting_sim(
    n_trees: int = 12,
    seed: int = 42,
    fp: FitParams | None = None,
) -> dict:
    """Run the full pipeline on a simulated plot and compare against ground truth."""
    xyz, truth = simulate_historic_plot(n_trees=n_trees, seed=seed)
    gp = inv.GroundParams()
    sp = inv.SegmentParams()
    fp = fp or FitParams()
    records = inv.process_cloud(xyz, None, gp, sp, fp)
    fitted = [r for r in records if r.fitted]

    matched_errs = []
    for t in truth:
        dists = [np.hypot(r.x - t["x"], r.y - t["y"]) for r in fitted]
        if dists and min(dists) < 0.75:
            best = fitted[int(np.argmin(dists))]
            matched_errs.append(best.dbh - t["dbh"])

    rmse_cm = float(np.sqrt(np.mean(np.square(matched_errs))) * 100) if matched_errs else float("nan")
    return {
        "truth_trees": len(truth),
        "detected_fitted": len(fitted),
        "matched": len(matched_errs),
        "failed": sum(r.status == "failed" for r in records),
        "dbh_rmse_cm": round(rmse_cm, 2),
        "rejections": inv.rejection_summary(records),
    }


if __name__ == "__main__":
    report = run_troubleshooting_sim()
    print("=== Simulation Troubleshooting Report ===")
    for k, v in report.items():
        print(f"  {k}: {v}")
