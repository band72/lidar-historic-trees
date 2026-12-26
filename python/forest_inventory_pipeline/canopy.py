"""
Rejected trunks under a tree crown: kept as low-probability trees (status ``canopy``).

A crown often hides its own trunk from the scanner, or the trunk is seen too poorly to fit. When
no trunk can be measured but the candidate rises into a crown, a tree probably stands there. It
gets a position to check and no measured DBH, only an estimate from its crown (allometry.py).

Crowns are looked for only over rejected trunk candidates. Searching the whole canopy for
crowns instead gave a wide live oak about eight of them on the 2022-03-08 drive.
"""

from __future__ import annotations

from dataclasses import dataclass, replace
from typing import Sequence

import numpy as np
from scipy.spatial import cKDTree

from . import allometry
from .records import STATUS_CANOPY, STATUS_FAILED, TreeRecord
from .structures import OverheadIndex

RADIUS = 2.5  # m around a candidate in which its crown is judged
MIN_AREA = 4.0  # m2 of crown seen from above within RADIUS
MIN_DEPTH = 1.5  # m between the crown's lowest and highest points (5th and 95th percentile)
#: foliage scatters in all directions, roofs, walls and wires do not (see _scatter): on real
#: clips building lines had up to 0.09 and crowns 0.10 to 0.52
MIN_SCATTER = 0.10
#: a long flat vertical plane through the candidate is a wall or fence under a tree
WALL_SHARE, WALL_LENGTH = 0.25, 1.5
STEM_RADIUS = 0.6  # m around a candidate in which something must lead up to the crown
MIN_SPACING = 3.0  # m to a measured tree, or to another tree of this kind

#: rejections that say what the object is instead of a trunk; a crown above does not change it
NOT_A_TREE = (
    "under a roof", "a post, not a trunk", "part of a wall", "strip is flat", "rejected:",
    "only reaches", "below the minimum", "internal error",
)


@dataclass
class Crown:
    top: float  # m above ground, of what was seen (a lower bound)
    area: float  # m2 within RADIUS
    scatter: float
    support: int  # points leading up to it


def _scatter(raw: np.ndarray) -> float:
    """
    Median over the points of the smallest / largest variance of what is within 0.4 m of each:
    0 on a plane or a line, 1 for an even ball of points.
    """
    sample = raw[:: max(1, len(raw) // 150)]
    ratios = []
    for idx in cKDTree(raw).query_ball_point(sample, 0.4):
        if len(idx) >= 8:
            w = np.linalg.eigvalsh(np.cov(raw[idx].T))
            ratios.append(max(w[0], 0.0) / max(w[2], 1e-12))
    return float(np.median(ratios)) if len(ratios) >= 10 else 0.0


def crown_over(overhead: OverheadIndex, x: float, y: float, min_height: float) -> Crown | None:
    """The tree crown that something at (x, y) rises into, or None."""
    if overhead.tree is None:
        return None
    # sorted: the result must not depend on the k-d tree's internal order
    idx = np.sort(np.asarray(overhead.tree.query_ball_point([x, y], RADIUS), dtype=np.int64))
    p = overhead.points[idx]
    stem = p[(np.hypot(p[:, 0] - x, p[:, 1] - y) <= STEM_RADIUS) & (p[:, 2] < 4.0), 2]
    if np.any(np.histogram(stem, bins=np.arange(1.5, 4.01, 0.5))[0] < 3):
        return None  # a gap: the crown belongs to something else
    high = p[:, 2] >= 2.5
    p, raw = p[high], overhead.raw[idx][high]
    if len(p) < 50:
        return None
    lo, hi = np.percentile(p[:, 2], [5, 95])
    area = len(np.unique(np.floor(p[:, :2] / 0.5).astype(np.int64), axis=0)) * 0.25
    if hi < min_height or hi - lo < MIN_DEPTH or area < MIN_AREA:
        return None
    scatter = _scatter(raw)
    if scatter < MIN_SCATTER:
        return None
    share, length = overhead.wall(x, y, 0.2)
    if share >= WALL_SHARE and length >= WALL_LENGTH:
        return None
    return Crown(float(np.percentile(p[:, 2], 99)), area, scatter, len(stem))


_SAID = "; the checks said: "
_NO_DBH = dict(
    dbh=float("nan"), dbh_se=float("nan"), view_sd=float("nan"), ci_low=float("nan"),
    ci_high=float("nan"), confidence=float("nan"), ci_method="", dbh_method="",
)
_CROWN = ("crown_height_m", "crown_diameter_m")


def without_estimate(r: TreeRecord, **changes) -> TreeRecord:
    """``r`` with the crown estimate removed, for when its status changes."""
    extra = {k: v for k, v in r.extra.items() if k not in _CROWN}
    return replace(r, **{**_NO_DBH, "extra": extra, **changes})


def with_estimate(r: TreeRecord, height: float, crown_diameter: float) -> TreeRecord:
    """``r`` with the DBH its crown suggests and the range of that estimate, if it has one."""
    e = allometry.estimate(height, crown_diameter)
    if e is None:
        return without_estimate(r)
    return replace(
        r,
        **{**_NO_DBH, "dbh": e.dbh, "ci_low": e.low, "ci_high": e.high,
           "confidence": allometry.CONFIDENCE, "ci_method": allometry.CI_METHOD,
           "dbh_method": allometry.METHOD},
        extra={**r.extra, "crown_height_m": round(height, 1),
               "crown_diameter_m": round(crown_diameter, 1)},
    )


def message(reason: str, top: float) -> str:
    return (
        f"no trunk measured, kept for its crown (seen up to {top:.1f} m); "
        f"low probability, DBH not measured{_SAID}{reason}"
    )


def drop_neighbours(records: Sequence[TreeRecord]) -> list[TreeRecord]:
    """
    ``canopy`` trees closer than ``MIN_SPACING`` to a measured tree or to an earlier one of
    their kind go back to ``failed``. For records put together from several tiles.
    """
    taken = [(r.x, r.y) for r in records if r.fitted]
    out = []
    for r in records:
        if r.status == STATUS_CANOPY:
            if any(np.hypot(r.x - x, r.y - y) < MIN_SPACING for x, y in taken):
                r = without_estimate(
                    r, status=STATUS_FAILED, message=r.message.split(_SAID, 1)[-1]
                )
            else:
                taken.append((r.x, r.y))
        out.append(r)
    return out


def keep_crowned(
    records: Sequence[TreeRecord], overhead: OverheadIndex, min_height: float = 4.0
) -> list[TreeRecord]:
    """
    ``records`` with rejected trunk candidates under a crown changed to status ``canopy``: at
    most one per ``MIN_SPACING``, the one with the most points leading up to the crown.
    Measured trees and all other rejections stay as they are.
    """
    taken = [(r.x, r.y) for r in records if r.fitted]
    found = []
    for r in records:
        if r.status != STATUS_FAILED or any(words in r.message for words in NOT_A_TREE):
            continue
        crown = crown_over(overhead, r.x, r.y, min_height)
        if crown is not None:
            found.append((-crown.support, r.tree_id, r, crown))
    changed, tops = {}, {}
    for _, tid, r, crown in sorted(found, key=lambda f: f[:2]):
        if any(np.hypot(r.x - x, r.y - y) < MIN_SPACING for x, y in taken):
            continue
        taken.append((r.x, r.y))
        changed[tid] = replace(
            r,
            status=STATUS_CANOPY,
            message=message(r.message, crown.top),
            extra=dict(r.extra),
        )
        tops[tid] = crown.top
    # the crowns' sizes once all trees are known: a crown ends halfway to the next tree
    trees = np.array(taken, dtype=float).reshape(-1, 2)
    high = overhead.points[overhead.points[:, 2] >= 2.5] if changed else None
    for tid, r in changed.items():
        spread = allometry.crown_spread(high, r.x, r.y, trees)
        changed[tid] = with_estimate(r, tops[tid], spread)
    return [changed.get(r.tree_id, r) for r in records]
