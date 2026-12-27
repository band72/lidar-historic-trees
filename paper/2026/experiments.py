"""
The simulated-scan experiment of the paper.

    python paper/2026/experiments.py scan WORK         # nine scans with known trunks (Node.js)
    python paper/2026/experiments.py new WORK          # this program, several settings
    python paper/2026/experiments.py old WORK OLD_CODE # the ICRA 2024 release (commit 5bc642e)
    python paper/2026/experiments.py table WORK        # results.json and the printed tables

OLD_CODE is a folder with that release's `python/` and `config/` (`git archive 5bc642e`) and the
compiled quickshift++ extension copied into it. The seeds were not used to develop the program or
to choose the presets. One thread per run: the ground filter varies between runs with more.
"""

import csv
import json
import os
import subprocess
import sys
import time
from concurrent.futures import ProcessPoolExecutor, ThreadPoolExecutor
from pathlib import Path

os.environ.setdefault("OMP_NUM_THREADS", "1")
os.environ.setdefault("LOG_LEVEL", "error")

import numpy as np

HERE = Path(__file__).resolve().parent
AREAS, SEEDS = ("forest", "park", "city"), (11, 12, 13)
SCANS = [f"{a}_{s}" for a in AREAS for s in SEEDS]
MATCH = 0.6  # m between a measured and a true trunk
SPARSE = dict(complete_partial_stems=True, min_surface_density=150.0, adaptive_surface_density=True)
STRICT = dict(min_stem_dominance=0.65, max_interior_fraction=0.10, min_trunk_inlier_ratio=0.35,
              min_dbh=0.12, pole_action="reject", short_action="reject")
NO_CHECKS = dict(reject_non_stems=False, reject_roof_posts=False, reject_posts=False,
                 reject_walls=False, pole_action="off", short_action="off")
SETTINGS = {
    "default": lambda area: {},
    "preset": lambda area: {"forest": SPARSE, "park": {}, "city": STRICT}[area],
    "no_checks": lambda area: NO_CHECKS,
    "no_ring": lambda area: dict(trunk_ground_ring=False),
}


def scan(work, name):
    area, seed = name.split("_")
    cmd = [sys.executable, str(HERE.parents[1] / "simulation" / "build.py"), "--export-cloud",
           str(work / f"{name}.npy"), "--area", area, "--set", f"seed={seed}"]
    return subprocess.run(cmd, capture_output=True, text=True, check=True).stdout.strip()


def run_new(job):
    work, name, setting = job
    from forest_inventory_pipeline import inventory as inv
    from forest_inventory_pipeline.traits.dbh.robust_fit import FitParams

    start = time.time()
    points = np.load(work / f"{name}.npy")[:, :3].astype(float)
    fit = FitParams(**SETTINGS[setting](name.split("_")[0]))
    records = inv.process_cloud(points, None, inv.GroundParams(), inv.SegmentParams(), fit)
    rows = [dict(x=r.x, y=r.y, dbh=r.dbh, low=r.ci_low, high=r.ci_high, arc=r.arc_coverage,
                 status=r.status, method=r.dbh_method) for r in records if r.fitted]
    out = dict(trees=rows, seconds=time.time() - start, points=len(points),
               canopy=[[r.x, r.y] for r in records if r.status == "canopy"])
    (work / f"new_{setting}_{name}.json").write_text(json.dumps(out, default=float))
    return f"{setting} {name}: {len(rows)} measured, {out['seconds']:.0f} s"


def run_old(job):
    work, name, code, voxel = job
    sys.meta_path[:] = [f for f in sys.meta_path if "editable" not in type(f).__module__.lower()
                        and "ScikitBuild" not in type(f).__name__]
    sys.path.insert(0, str(Path(code) / "python"))
    import yaml
    from forest_inventory_pipeline import Cloud, fip
    from forest_inventory_pipeline.preprocess import normalize_height, segment_ground
    from forest_inventory_pipeline.traits.dbh import estimate_dbh

    start = time.time()
    config = yaml.safe_load((Path(code) / "config" / "dbh.yaml").read_text())
    cluster = config["cluster"] | {"voxel_size": voxel}
    cloud = Cloud.from_points(np.load(work / f"{name}.npy")[:, :3].astype(np.float64))
    ground, rest = segment_ground(cloud, **config["ground_seg"])
    cloud = normalize_height(non_ground_cloud=rest, ground_cloud=ground, **config["normalize"])
    trees, _ = estimate_dbh(fip._segment_instance(cloud, **cluster), voxel_size=voxel,
                            ransac_iterations=config["fitting"]["ransac_iterations"])
    rows = [dict(x=float(p[0]), y=float(p[1]), dbh=float(d)) for p, d in trees]
    out = dict(trees=rows, seconds=time.time() - start)
    (work / f"old_{int(voxel * 100)}cm_{name}.json").write_text(json.dumps(out))
    return f"old {voxel} {name}: {len(rows)} measured, {out['seconds']:.0f} s"


def match(trees, truth):
    """Pairs (tree, true trunk), nearest first, each used once."""
    if not trees:
        return []
    d = np.hypot(*(np.array([[t["x"], t["y"]] for t in trees])[:, None] - truth[None, :, :2]).transpose(2, 0, 1))
    pairs, used_i, used_j = [], set(), set()
    for k in np.argsort(d, axis=None):
        i, j = np.unravel_index(k, d.shape)
        if d[i, j] > MATCH:
            break
        if i not in used_i and j not in used_j:
            used_i.add(i)
            used_j.add(j)
            pairs.append((int(i), int(j)))
    return pairs


def table(work):
    results = {}
    kinds = [f"new_{s}" for s in SETTINGS] + ["old_15cm", "old_5cm"]
    for kind in kinds:
        if not all((work / f"{kind}_{name}.json").exists() for name in SCANS):
            print(kind, "is not complete: left out")
            continue
        for area in (*AREAS, "all"):
            n = found = measured = 0
            err, inside, width, seconds, truth_d, arc = [], [], [], [], [], []
            for name in SCANS:
                path = work / f"{kind}_{name}.json"
                if (area != "all" and not name.startswith(area)) or not path.exists():
                    continue
                with open(work / f"{name}_truth.csv") as f:
                    truth = np.array([[float(r[k]) for k in ("x", "y", "dbh")] for r in csv.DictReader(f)])
                run = json.loads(path.read_text())
                pairs = match(run["trees"], truth)
                n, found, measured = n + len(truth), found + len(pairs), measured + len(run["trees"])
                seconds.append(run["seconds"])
                for i, j in pairs:
                    t = run["trees"][i]
                    err.append(100 * (t["dbh"] - truth[j, 2]))
                    truth_d.append(100 * truth[j, 2])
                    if "low" in t:
                        inside.append(t["low"] <= truth[j, 2] <= t["high"])
                        width.append(50 * (t["high"] - t["low"]))
                        arc.append(t["arc"])
            if not n:
                continue
            e = np.array(err)
            results[f"{kind}/{area}"] = dict(
                true=n, found=found, false=measured - found, recall=found / n,
                precision=found / max(measured, 1), rmse_cm=float(np.sqrt((e**2).mean())),
                bias_cm=float(e.mean()), median_abs_cm=float(np.median(abs(e))),
                ci_coverage=float(np.mean(inside)) if inside else None,
                ci_half_width_cm=float(np.median(width)) if width else None,
                seconds=float(np.mean(seconds)), scans=len(seconds),
                errors_cm=[round(v, 3) for v in err], true_cm=[round(v, 2) for v in truth_d],
                arc=[round(float(a), 3) for a in arc],
            )
    (HERE / "results.json").write_text(json.dumps(results, indent=1))
    for k, r in results.items():
        ci = f"{r['ci_coverage']:.1%} +-{r['ci_half_width_cm']:.2f}" if r["ci_coverage"] is not None else "-"
        print(f"{k:20} found {r['found']}/{r['true']} false {r['false']:4} RMSE {r['rmse_cm']:6.2f} "
              f"bias {r['bias_cm']:+6.2f} med {r['median_abs_cm']:5.2f} CI {ci} {r['seconds']:.0f} s")


if __name__ == "__main__":
    step, work = sys.argv[1], Path(sys.argv[2]).resolve()
    work.mkdir(parents=True, exist_ok=True)
    if step == "scan":
        with ThreadPoolExecutor(4) as pool:
            print(*pool.map(lambda n: scan(work, n), SCANS), sep="\n")
    elif step == "table":
        table(work)
    else:
        jobs = ([(work, n, s) for s in SETTINGS for n in SCANS] if step == "new"
                else [(work, n, sys.argv[3], v) for v in (0.15, 0.05) for n in SCANS])
        with ProcessPoolExecutor(5) as pool:
            for line in pool.map(run_new if step == "new" else run_old, jobs):
                print(line, flush=True)
