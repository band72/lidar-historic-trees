"""
Compare two inventories of the SAME cloud: which trees were lost, gained or changed. Exits 1
when more trees were lost than allowed. Run it before releasing a segmentation or fitting change:

    fip inventory segment.laz -o before -e csv     # with the released version
    fip inventory segment.laz -o after -e csv      # with the change
    python scripts/evaluation/compare_inventories.py before/trees.csv after/trees.csv

Use the same OMP_NUM_THREADS for both runs: the ground filter depends slightly on the thread
count, which alone can move a few borderline trees. A changed list is not better or worse by itself: look at the lost AND gained positions in the
cloud before accepting the change.
"""

from __future__ import annotations

import argparse
import sys

import numpy as np
import pandas as pd
from scipy.optimize import linear_sum_assignment
from scipy.spatial.distance import cdist

from forest_inventory_pipeline.units import to_metres


def load(path: str) -> pd.DataFrame:
    """All rows of a trees.csv with x and y in metres."""
    t = pd.read_csv(path)
    if len(t):
        t[["x", "y"]] = to_metres(t[["x", "y"]], str(t["length_unit"].iloc[0]))
    return t


def match(a: pd.DataFrame, b: pd.DataFrame, radius: float) -> tuple[np.ndarray, np.ndarray]:
    """One-to-one nearest matching within ``radius``; returns the matched row numbers."""
    if not len(a) or not len(b):
        return np.array([], dtype=int), np.array([], dtype=int)
    d = cdist(a[["x", "y"]], b[["x", "y"]])
    # capping the cost stops one far pair from breaking up several close ones
    i, j = linear_sum_assignment(np.minimum(d, 2 * radius))
    keep = d[i, j] <= radius
    return i[keep], j[keep]


def compare(before: pd.DataFrame, after: pd.DataFrame, radius: float = 0.5) -> dict:
    a, b = (t[t["status"].isin(["ok", "warning"])].reset_index(drop=True) for t in (before, after))
    i, j = match(a, b, radius)
    return dict(
        before=a,
        after=b,
        lost=a.drop(index=i),
        gained=b.drop(index=j),
        dbh_change_cm=b["dbh_cm"].to_numpy()[j] - a["dbh_cm"].to_numpy()[i],
    )


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(
        description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter
    )
    ap.add_argument("before")
    ap.add_argument("after")
    ap.add_argument("--radius", type=float, default=0.5, help="matching distance (m)")
    ap.add_argument("--max-lost", type=int, default=0, help="lost trees allowed before exit 1")
    args = ap.parse_args(argv)
    r = compare(load(args.before), load(args.after), args.radius)
    for name in ("before", "after"):
        t = r[name]
        print(f"{name}: {len(t)} fitted, {(t['status'] == 'ok').sum()} ok")
    change = np.abs(r["dbh_change_cm"])
    print(f"matched {len(change)}, DBH moved by more than 1 cm: {(change > 1).sum()}")
    for name in ("lost", "gained"):
        t = r[name]
        print(f"{name} {len(t)} ({(t['status'] == 'ok').sum()} ok)")
        for _, row in t.iterrows():
            print(f"  x {row['x']:.2f} m  y {row['y']:.2f} m  DBH {row['dbh_cm']:.1f} cm  {row['status']}")
    if len(r["lost"]) > args.max_lost:
        print(f"CHECK: {len(r['lost'])} trees lost (allowed {args.max_lost}); inspect them in the cloud")
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
