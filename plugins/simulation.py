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
        "truth": truth,
        "records": [
            {
                "id": r.tree_id,
                "x": round(float(r.x), 3),
                "y": round(float(r.y), 3),
                "dbh_cm": round(float(r.dbh * 100), 1) if r.fitted else None,
                "status": r.status,
                "message": r.message,
            }
            for r in records
        ],
    }


def export_simulation_html(report: dict, out_path: Path = Path("fip_output/simulation_report.html")) -> Path:
    """Write a standalone, single-page interactive HTML simulation report."""
    out_path.parent.mkdir(parents=True, exist_ok=True)
    truth_json = json.dumps(report["truth"])
    recs_json = json.dumps(report["records"])
    rej_rows = "".join(
        f"<tr><td>{r['reason']}</td><td>{r['count']}</td><td>{r['setting']}</td></tr>"
        for r in report["rejections"]
    ) or "<tr><td colspan='3'>No rejections</td></tr>"

    html = f"""<!DOCTYPE html>
<html lang="en">
<head>
<meta charset="utf-8">
<title>LiDAR Tree Detection Simulation</title>
<style>
  body {{ font-family: system-ui, sans-serif; margin: 24px; background: #f7f9fc; color: #1f2937; }}
  h1 {{ margin: 0 0 6px; color: #1b4f72; }}
  .cards {{ display: flex; gap: 12px; flex-wrap: wrap; margin: 16px 0; }}
  .card {{ background: #fff; border: 1px solid #d1d5db; border-radius: 8px; padding: 12px 18px; min-width: 130px; }}
  .card .val {{ font-size: 24px; font-weight: 700; color: #1b4f72; }}
  .grid {{ display: grid; grid-template-columns: 1.2fr 1fr; gap: 20px; align-items: start; }}
  canvas {{ background: #fff; border: 1px solid #d1d5db; border-radius: 8px; width: 100%; height: 440px; }}
  table {{ width: 100%; border-collapse: collapse; background: #fff; border-radius: 8px; overflow: hidden; }}
  th, td {{ padding: 8px 10px; border-bottom: 1px solid #e5e7eb; text-align: left; font-size: 13px; }}
  th {{ background: #1b4f72; color: #fff; }}
  #tip {{ font-size: 13px; margin-top: 8px; color: #374151; min-height: 20px; }}
</style>
</head>
<body>
  <h1>LiDAR Tree Detection — One-Page Simulation</h1>
  <div>Green dashed = Ground Truth &nbsp;|&nbsp; Blue = OK &nbsp;|&nbsp; Orange = Warning &nbsp;|&nbsp; Red = Failed</div>
  <div class="cards">
    <div class="card"><div>Truth Trees</div><div class="val">{report['truth_trees']}</div></div>
    <div class="card"><div>Detected (Fitted)</div><div class="val">{report['detected_fitted']}</div></div>
    <div class="card"><div>Matched</div><div class="val">{report['matched']}</div></div>
    <div class="card"><div>Failed</div><div class="val">{report['failed']}</div></div>
    <div class="card"><div>DBH RMSE</div><div class="val">{report['dbh_rmse_cm']} cm</div></div>
  </div>
  <div class="grid">
    <div>
      <canvas id="plot" width="600" height="440"></canvas>
      <div id="tip">Hover over a tree to inspect coordinates and DBH.</div>
    </div>
    <div>
      <h3>Rejection Breakdown</h3>
      <table><thead><tr><th>Reason</th><th>Count</th><th>Setting to Try</th></tr></thead><tbody>{rej_rows}</tbody></table>
    </div>
  </div>
<script>
const truth = {truth_json};
const recs = {recs_json};
const cv = document.getElementById('plot'), ctx = cv.getContext('2d'), tip = document.getElementById('tip');
const xs = [...truth.map(t=>t.x), ...recs.map(r=>r.x)], ys = [...truth.map(t=>t.y), ...recs.map(r=>r.y)];
const minX = Math.min(...xs)-2, maxX = Math.max(...xs)+2, minY = Math.min(...ys)-2, maxY = Math.max(...ys)+2;
const sx = x => 30 + (x - minX) / (maxX - minX || 1) * (cv.width - 60);
const sy = y => cv.height - 30 - (y - minY) / (maxY - minY || 1) * (cv.height - 60);
function draw() {{
  ctx.clearRect(0, 0, cv.width, cv.height);
  truth.forEach((t, i) => {{
    ctx.save(); ctx.setLineDash([4,3]); ctx.strokeStyle = '#16a34a'; ctx.lineWidth = 2;
    ctx.beginPath(); ctx.arc(sx(t.x), sy(t.y), Math.max(6, t.dbh*18), 0, 2*Math.PI); ctx.stroke(); ctx.restore();
  }});
  recs.forEach(r => {{
    ctx.fillStyle = r.status==='ok' ? '#2563eb' : (r.status==='warning' ? '#d97706' : '#dc2626');
    ctx.beginPath(); ctx.arc(sx(r.x), sy(r.y), r.dbh_cm ? Math.max(4, r.dbh_cm*0.18) : 5, 0, 2*Math.PI); ctx.fill();
  }});
}}
draw();
cv.onmousemove = e => {{
  const rect = cv.getBoundingClientRect(), mx = (e.clientX - rect.left)*(cv.width/rect.width), my = (e.clientY - rect.top)*(cv.height/rect.height);
  let best = null, bd = 14;
  recs.forEach(r => {{ const d = Math.hypot(sx(r.x)-mx, sy(r.y)-my); if (d < bd) {{ bd = d; best = r; }} }});
  tip.textContent = best ? `Tree ${{best.id}} (${{best.status}}): (${{best.x}}, ${{best.y}}) m · DBH: ${{best.dbh_cm ?? 'N/A'}} cm ${{best.message ? '· ' + best.message : ''}}` : 'Hover over a tree to inspect coordinates and DBH.';
}};
</script>
</body>
</html>"""
    out_path.write_text(html, encoding="utf-8")
    return out_path


if __name__ == "__main__":
    report = run_troubleshooting_sim()
    html_path = export_simulation_html(report)
    print("=== Simulation Troubleshooting Report ===")
    for k in ("truth_trees", "detected_fitted", "matched", "failed", "dbh_rmse_cm"):
        print(f"  {k}: {report[k]}")
    print(f"  html: {html_path}")
