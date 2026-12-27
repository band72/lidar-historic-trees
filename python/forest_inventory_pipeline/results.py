# MIT License
#
# Copyright (c) 2024 Meher Malladi, Luca Lobefaro, Tiziano Guadagnino, Cyrill Stachniss
#
# Permission is hereby granted, free of charge, to any person obtaining a copy
# of this software and associated documentation files (the "Software"), to deal
# in the Software without restriction, including without limitation the rights
# to use, copy, modify, merge, publish, distribute, sublicense, and/or sell
# copies of the Software, and to permit persons to whom the Software is
# furnished to do so, subject to the following conditions:
#
# The above copyright notice and this permission notice shall be included in all
# copies or substantial portions of the Software.
#
# THE SOFTWARE IS PROVIDED "AS IS", WITHOUT WARRANTY OF ANY KIND, EXPRESS OR
# IMPLIED, INCLUDING BUT NOT LIMITED TO THE WARRANTIES OF MERCHANTABILITY,
# FITNESS FOR A PARTICULAR PURPOSE AND NONINFRINGEMENT. IN NO EVENT SHALL THE
# AUTHORS OR COPYRIGHT HOLDERS BE LIABLE FOR ANY CLAIM, DAMAGES OR OTHER
# LIABILITY, WHETHER IN AN ACTION OF CONTRACT, TORT OR OTHERWISE, ARISING FROM,
# OUT OF OR IN CONNECTION WITH THE SOFTWARE OR THE USE OR OTHER DEALINGS IN THE
# SOFTWARE.
"""Tree records after the fit: duplicates, reviewer decisions, totals and the airborne hint."""

from __future__ import annotations

from typing import Mapping, Sequence

import numpy as np
from scipy.spatial import KDTree

from . import canopy
from .records import (
    STATUS_ADDED,
    STATUS_CANOPY,
    STATUS_EXCLUDED,
    STATUS_FAILED,
    STATUS_OK,
    STATUS_WARNING,
    TreeRecord,
)
from .utils import logger


def is_recovered(record: TreeRecord) -> bool:
    """A tree kept by a second try: without its limb points (rain.py), or by its shaft."""
    return record.fitted and "yes" in (
        record.extra.get("rain_filtered"), record.extra.get("shaft_followed")
    )


def dedupe_stems(records: list[TreeRecord]) -> list[TreeRecord]:
    """
    Drop duplicate estimates of one stem (its points were split across two clusters).

    Two real stems cannot overlap at breast height, so when one fitted centre lies inside
    another fitted circle, only the estimate with more band inliers is kept. A tree kept
    by a second try gives way to a normally fitted one that it overlaps at all.
    """
    fitted = [r for r in records if r.fitted]
    if len(fitted) < 2:
        return records
    xy = np.array([[r.x, r.y] for r in fitted])
    radius = np.array([r.dbh / 2 for r in fitted])
    support = np.array([r.n_band_points * r.inlier_ratio for r in fitted])
    is_vw = np.array([(r.dbh_method or "").startswith("visible width") for r in fitted])
    recovered = np.array([is_recovered(r) for r in fitted])
    tree = KDTree(xy)
    drop: set[int] = set()
    for i in np.lexsort((-support, recovered)):  # normally fitted trees first
        if fitted[i].tree_id in drop:
            continue
        for j in tree.query_ball_point(xy[i], r=float(2.0 * radius.max())):
            if j == i or fitted[j].tree_id in drop or recovered[j] < recovered[i]:
                continue
            if recovered[j] == recovered[i] and support[j] > support[i]:
                continue
            scale = 1.5 if (is_vw[i] or is_vw[j]) else 1.0
            reach = scale * max(radius[i], radius[j])
            if recovered[j] != recovered[i]:
                reach = max(reach, radius[i] + radius[j])
            if np.linalg.norm(xy[i] - xy[j]) < reach:
                drop.add(fitted[j].tree_id)
                logger.debug(
                    f"tree {fitted[j].tree_id} duplicates tree {fitted[i].tree_id} (overlapping stems); dropped"
                )
    if drop:
        logger.info(f"removed {len(drop)} duplicate stem estimates")
    return [r for r in records if r.tree_id not in drop]


def apply_exclusions(
    records: Sequence[TreeRecord],
    excluded: set[int] | Sequence[int] | dict[int, str],
) -> list[TreeRecord]:
    """
    Records with the given tree ids marked ``excluded`` (by a reviewer).

    ``excluded`` is a collection of tree ids, or ``{tree_id: reason}`` (e.g. "shrub"); a
    reason is added to the message and to the ``exclusion_reason`` column.

    Returns new records for the excluded trees and leaves the input untouched, so cached
    fits can be shared. Excluded trees stay in the CSV with their measurements and status
    ``excluded``, and are left out of totals, maps, DXF and GeoJSON.
    """
    from dataclasses import replace

    reasons = (
        {int(k): str(v or "") for k, v in excluded.items()}
        if isinstance(excluded, dict)
        else {int(i): "" for i in excluded}
    )
    out = []
    for r in records:
        if r.tree_id in reasons and r.status != STATUS_FAILED:
            reason = reasons[r.tree_id]
            note = (
                "excluded by reviewer"
                + (f": {reason}" if reason else "")
                + (f" (was {r.status}: {r.message})" if r.message else f" (was {r.status})")
            )
            extra = dict(r.extra)
            extra["exclusion_reason"] = reason
            out.append(replace(r, status=STATUS_EXCLUDED, message=note, extra=extra))
        else:
            out.append(r)
    return out


def apply_additions(
    records: Sequence[TreeRecord], added: Mapping[int, str] | Sequence[int]
) -> list[TreeRecord]:
    """
    Records with the given (failed) tree ids kept as trees by a reviewer: status ``added``,
    a position without a measured DBH. Like :func:`apply_exclusions`, returns new records and
    leaves the input untouched.
    """
    from dataclasses import replace

    reasons = (
        {int(k): str(v or "") for k, v in added.items()}
        if isinstance(added, Mapping)
        else {int(i): "" for i in added}
    )
    out = []
    for r in records:
        if r.tree_id in reasons and r.status in (STATUS_FAILED, STATUS_CANOPY):
            reason = reasons[r.tree_id]
            note = (
                "kept as a tree by reviewer"
                + (f": {reason}" if reason else "")
                + f"; DBH not measured (the checks said: {r.message})"
            )
            extra = dict(r.extra)
            extra["exclusion_reason"] = reason
            out.append(canopy.without_estimate(
                replace(r, extra=extra), status=STATUS_ADDED, message=note
            ))
        else:
            out.append(r)
    return out


def summarize(records: Sequence[TreeRecord]) -> dict:
    statuses = [r.status for r in records]
    fitted = [r for r in records if r.fitted]
    dbh = np.array([r.dbh for r in fitted]) if fitted else np.array([])
    return dict(
        total=len(records),
        ok=statuses.count(STATUS_OK),
        warning=statuses.count(STATUS_WARNING),
        failed=statuses.count(STATUS_FAILED),
        excluded=statuses.count(STATUS_EXCLUDED),
        added=statuses.count(STATUS_ADDED),
        canopy=statuses.count(STATUS_CANOPY),
        mean_dbh=float(dbh.mean()) if len(dbh) else float("nan"),
        basal_area_m2=float(np.sum(np.pi * (dbh / 2) ** 2)) if len(dbh) else 0.0,
    )


#: a run looks like crowns/clutter fitted as stems (sparse airborne data) when at least this many
#: trees were fitted, more than this share of them carry warnings, and their median DBH
#: exceeds the limit
AIRBORNE_MIN_FITTED = 5
AIRBORNE_WARNING_SHARE = 0.9
AIRBORNE_MEDIAN_DBH_M = 1.0
#: appended to the message of every fitted tree in the exports of such a run
AIRBORNE_ROW_NOTE = "possible crown/clutter fit, not a trunk (see warnings in run.json)"


def airborne_crown_fit_check(records: Sequence[TreeRecord]) -> dict | None:
    """
    Detect a stem-band run on data that cannot show stems, such as sparse airborne LiDAR.

    There the "stems" are crown or ground clutter: nearly every fit carries a warning and the
    median DBH is absurd (a USGS airborne tile gave a mean DBH of 90.7 in with 0 ok).

    :return: ``dict(fitted, warning_share, median_dbh_m)`` when more than 90 % of at least 5
        fitted trees have warnings and their median DBH exceeds 1 m; otherwise None.
    """
    fitted = [r for r in records if r.fitted]
    if len(fitted) < AIRBORNE_MIN_FITTED:
        return None
    share = sum(r.status == STATUS_WARNING for r in fitted) / len(fitted)
    median = float(np.median([r.dbh for r in fitted]))
    if share > AIRBORNE_WARNING_SHARE and median > AIRBORNE_MEDIAN_DBH_M:
        return dict(fitted=len(fitted), warning_share=share, median_dbh_m=median)
    return None


def airborne_suggestion(check: dict) -> str:
    """The advice to show with a positive :func:`airborne_crown_fit_check`."""
    return (
        f"{check['warning_share']:.0%} of {check['fitted']} fitted trees have warnings and the "
        f"median DBH is {check['median_dbh_m'] * 100:.0f} cm: this looks like crowns or clutter "
        "fitted as stems, typical of sparse airborne LiDAR with few trunk returns. In the web "
        "app, choose the 'Airborne canopy screening + DBH attempt' workflow under 2 · Find "
        "trees; otherwise check the scan covers trunks at breast height."
    )
