"""Figures of the paper from results.json:  python paper/2026/figures.py"""

import json
from pathlib import Path

import matplotlib

matplotlib.use("Agg")
import matplotlib.pyplot as plt
import numpy as np

HERE = Path(__file__).resolve().parent
R = json.loads((HERE / "results.json").read_text())
plt.rcParams.update({"font.family": "serif", "font.size": 8, "axes.spines.top": False,
                     "axes.spines.right": False, "pdf.fonttype": 42})
OLD, NEW = "#b5532a", "#1b6e5a"

fig, ax = plt.subplots(1, 2, figsize=(3.45, 1.95), gridspec_kw={"width_ratios": [1, 1.05]})
for key, colour, marker, name in (("old_15cm/all", OLD, "^", "2024 release"),
                                  ("new_default/all", NEW, "o", "this work")):
    true, err = np.array(R[key]["true_cm"]), np.array(R[key]["errors_cm"])
    ax[0].scatter(true, true + err, s=5, c=colour, marker=marker, lw=0, alpha=0.6, label=name)
    e = np.sort(abs(err))
    ax[1].step(e, np.arange(1, len(e) + 1) / len(e) * 100, c=colour, lw=1.4)
top = 95
ax[0].plot([0, top], [0, top], c="0.4", lw=0.7, ls="--")
ax[0].set(xlim=(0, top), ylim=(0, top), xlabel="true DBH (cm)", ylabel="estimated DBH (cm)")
ax[0].legend(frameon=False, fontsize=6.5, loc="upper left", handletextpad=0.1, borderaxespad=0)
ax[1].set(xscale="log", xlim=(0.02, 60), ylim=(0, 100), xlabel="absolute error (cm)",
          ylabel="share of matched trees (%)")
ax[1].set_xticks([0.1, 1, 10], ["0.1", "1", "10"])
ax[1].text(0.028, 55, "this\nwork", color=NEW, fontsize=7)
ax[1].text(11, 60, "2024\nrelease", color=OLD, fontsize=7)
fig.tight_layout(pad=0.3, w_pad=1.2)
fig.savefig(HERE / "fig_dbh.pdf")

# every number of the text and tables: \R{new_default/all/rmse_cm}
lines = []
for key, r in R.items():
    for name, v in r.items():
        if isinstance(v, list) or v is None:
            continue
        if name in ("recall", "precision", "ci_coverage"):
            text = f"{100 * v:.1f}"
        elif isinstance(v, int):
            text = f"{v}"
        elif name == "bias_cm":
            text = f"${v:+.2f}$"
        else:
            text = f"{v:.0f}" if name == "seconds" else f"{v:.2f}"
        lines.append(rf"\expandafter\def\csname r:{key}/{name}\endcsname{{{text}}}")
(HERE / "numbers.tex").write_text("\n".join(lines) + "\n")

# the real drive, east up to save height
import csv  # noqa: E402

DRIVE = HERE.parents[1] / "docs/real_data/2022-03-08_drive/trees_merged_wgs84.csv"
rows = list(csv.DictReader(DRIVE.open()))
n, e, d = (np.array([float(r[k]) for r in rows]) for k in ("utm_n", "utm_e", "dbh"))
low = np.array(["lower bound" in r["dbh_method"] for r in rows])
both = np.array([bool(r["also_seen_in"]) for r in rows])
x, y = n - n.min(), e.max() - e
fig, ax = plt.subplots(figsize=(7.1, 2.0))
ax.scatter(x[~low], y[~low], s=(d[~low] * 9) ** 2, facecolors="none", edgecolors="0.25", lw=0.7,
           label="tree, circle grows with DBH")
ax.scatter(x[low], y[low], s=16, marker="^", c=OLD, lw=0, label="DBH is a lower bound")
ax.scatter(x[both], y[both], s=5, c="#2b5fa8", lw=0, label="also seen in another segment")
ax.set(aspect="equal", xlabel="distance north (m)", ylabel="distance west (m)")
ax.legend(frameon=False, fontsize=7, loc="lower left", bbox_to_anchor=(0, 1), ncol=3, borderaxespad=0)
fig.tight_layout(pad=0.3)
fig.savefig(HERE / "fig_drive.pdf")
print(len(rows), "trees,", low.sum(), "lower bound,", both.sum(), "seen twice")
