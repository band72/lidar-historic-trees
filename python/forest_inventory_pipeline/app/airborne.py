"""Crown measurements and DXF drawings of an airborne run (the app's page, ZIP and folder export)."""

from __future__ import annotations

import math
import tempfile
from dataclasses import dataclass
from pathlib import Path
from typing import Iterable, Mapping, Sequence

import numpy as np
import pandas as pd

from forest_inventory_pipeline import allometry
from forest_inventory_pipeline.canopy import with_estimate
from forest_inventory_pipeline.plugins import ExportContext, load_plugins, registry
from forest_inventory_pipeline.records import STATUS_CANOPY, TreeRecord
from forest_inventory_pipeline.utils import logger


@dataclass(frozen=True)
class Crown:
    """One canopy candidate; lengths in metres."""

    candidate: int
    x: float
    y: float
    top_height: float  # 95th percentile of the candidate's points above ground
    points: int
    height: float = math.nan  # 99th percentile
    diameter: float = math.nan  # of the circle with the crown's area from above
    cut_off: bool = False  # reaches the top of the selected height range: may be taller


def measure(trees: Mapping[int, np.ndarray], max_z: float = math.inf) -> list[Crown]:
    """Position and size of every candidate, from its height-normalized points."""
    out = []
    for i, p in sorted(trees.items()):
        x, y = np.median(p[p[:, 2] >= np.percentile(p[:, 2], 98), :2], axis=0)
        top, height = np.percentile(p[:, 2], [95, 99])
        out.append(Crown(int(i), float(x), float(y), float(top), len(p), float(height),
                         allometry.footprint_diameter(p), bool(height > max_z - 0.5)))
    return out


def crown_table(crowns: Sequence[Crown], units) -> pd.DataFrame:
    """The candidates with x, y in ``units`` (``x_display``) and the DBH each crown suggests."""
    rows = []
    for c in crowns:
        e = allometry.estimate(c.height, c.diameter)
        d, lo, hi = (e.dbh, e.low, e.high) if e else (math.nan,) * 3
        rows.append(dict(
            candidate=c.candidate, x_display=float(units.L(c.x)), y_display=float(units.L(c.y)),
            top_height_m=c.top_height, points=c.points, crown_diameter_m=round(c.diameter, 1),
            dbh_estimate=round(float(units.D(d)), 1), dbh_estimate_low=round(float(units.D(lo)), 1),
            dbh_estimate_high=round(float(units.D(hi)), 1),
            dbh_method=allometry.METHOD if e else "",
            height_cut_off=c.cut_off,
        ))
    return pd.DataFrame(rows, columns=[
        "candidate", "x_display", "y_display", "top_height_m", "points", "crown_diameter_m",
        "dbh_estimate", "dbh_estimate_low", "dbh_estimate_high", "dbh_method", "height_cut_off",
    ])


def crown_csv(df: pd.DataFrame, units) -> pd.DataFrame:
    """:func:`crown_table` with the units in the column names, for the table and the CSV."""
    dl = "in" if units.feet else "cm"
    return df.rename(columns={
        "x_display": f"x_{units.unit}", "y_display": f"y_{units.unit}",
        **{c: f"{c}_{dl}" for c in ("dbh_estimate", "dbh_estimate_low", "dbh_estimate_high")},
    })


def bundle_drawings(
    stems: Sequence[TreeRecord],
    crowns: Iterable[Crown],
    context: ExportContext,
) -> dict[str, bytes]:
    """
    ``{file name: content}``: ``stems.dxf`` (DBH circles at their true elevation) and
    ``canopy_candidates.dxf`` (a numbered cross per crown, as a flat plan at elevation 0: the
    screening keeps no ground elevation). Two files, because the numbers of stems and crowns do
    not belong together. What is empty is left out, and a drawing that fails becomes a note, so
    that the rest of the package is still delivered.

    The crosses are labelled with the DBH estimated from the crown.
    """
    load_plugins()
    marks = [
        with_estimate(TreeRecord(
            tree_id=c.candidate, status=STATUS_CANOPY, x=c.x, y=c.y, ground_z=0.0,
            breast_height=context.breast_height, bh_elevation=0.0, n_points=c.points,
        ), c.height, c.diameter)
        for c in crowns
    ]
    out: dict[str, bytes] = {}
    errors = []
    for name, records, options in (
        ("stems.dxf", [r for r in stems if r.located], {}),
        ("canopy_candidates.dxf", marks, {"z_mode": "plan"}),
    ):
        if not records:
            continue
        try:
            with tempfile.TemporaryDirectory() as tmp:
                path = Path(tmp) / name
                registry.exporters["dxf"].export(records, path, context, **options)
                out[name] = path.read_bytes()
        except Exception as exc:
            logger.exception(f"airborne package: {name} failed")
            errors.append(f"{name}: {type(exc).__name__}: {exc}")
    if errors:
        out["DXF_NOT_WRITTEN.txt"] = ("\n".join(errors) + "\n").encode("utf-8")
    return out
