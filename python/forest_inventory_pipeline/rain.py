"""
Rain filter: which points of a cluster belong to the trunk, and which to limbs.

A drop of rain is placed on every point and runs downhill from point to point. On a trunk it runs
almost straight down to the base; on a limb it runs sideways, or drips off and never reaches the
base. ``trunk_points`` keeps the points whose drop reaches the base along a steep path.

``inventory.fit_trees`` uses it only for clusters the stem fit rejected, and only when
``fit.rain_retry`` is on: trees that fit anyway are never filtered, so their DBH cannot change.
"""

from __future__ import annotations

import numpy as np
from scipy.spatial import cKDTree

from .errors import FitError
from .traits.dbh.robust_fit import VISIBLE_WIDTH, FitParams, StemFit

#: the flow is computed on points thinned to this grid (m)
CELL = 0.02
#: a drop runs to a lower point at most this far away (m)
STEP = 0.07
#: with no such point it falls through at most this much scan gap (m) ...
GAP = 0.50
#: ... landing within this distance (m) sideways, plus what the cutoff angle allows over the fall
LANDING = 0.06
#: the steepness of a path is judged over this much descent (m)
RUN = 0.30
#: points up to this far (m) above the lowest 1 % of the cluster are its base
BASE = 0.10
#: a point counts as lower when it is lower by more than this (m)
MIN_DROP = 0.004
NEIGHBOURS = 40


def trunk_points(points: np.ndarray, cutoff_deg: float) -> np.ndarray:
    """
    Boolean mask of the points whose drop reaches the base of the cluster along a path at least
    ``cutoff_deg`` degrees above horizontal.

    :param points: (N, 3) height-normalized points of ONE cluster.
    """
    points = np.asarray(points, dtype=float)
    if len(points) == 0:
        return np.zeros(0, bool)
    _, first, inverse = np.unique(
        np.floor(points / CELL).astype(np.int64), axis=0, return_index=True, return_inverse=True
    )
    q = points[first]
    z = q[:, 2]
    drift = 1.0 / np.tan(np.radians(cutoff_deg))  # sideways metres allowed per metre of descent
    low = np.percentile(z, 1)
    base = z <= low + BASE

    down = _steepest_lower_neighbour(q)
    stuck = np.flatnonzero((down < 0) & ~base)
    down[stuck] = _landing_point(q, stuck, drift)
    here = np.arange(len(q))
    down = np.where(down < 0, here, down)

    # every move goes down, so following the moves ends at one last point per drop
    last = down
    while True:
        further = last[last]
        if np.array_equal(further, last):
            break
        last = further

    at = here
    while True:  # follow each drop until it has descended RUN (or stopped)
        moved = np.where(z - z[at] < RUN, down[at], at)
        if np.array_equal(moved, at):
            break
        at = moved
    descent = np.maximum(z - z[at], 0.05)
    sideways = np.hypot(*(q[:, :2] - q[at, :2]).T)
    steep = sideways <= descent * drift
    return (base | (base[last] & steep))[inverse.ravel()]


def _steepest_lower_neighbour(q: np.ndarray) -> np.ndarray:
    """For each point the neighbour a drop runs to, or -1."""
    n = len(q)
    if n < 2:
        return np.full(n, -1)
    dist, idx = cKDTree(q).query(q, k=min(NEIGHBOURS, n), distance_upper_bound=STEP)
    found = np.isfinite(dist)
    idx = np.where(found, idx, 0)
    dz = q[idx, 2] - q[:, None, 2]
    lower = found & (dz < -MIN_DROP)
    # steepest first; of equally steep neighbours the lower one
    score = np.where(lower, dz / np.maximum(dist, 1e-6) + 0.5 * dz / STEP, np.inf)
    best = score.argmin(axis=1)
    rows = np.arange(n)
    return np.where(np.isfinite(score[rows, best]), idx[rows, best], -1)


def _landing_point(q: np.ndarray, drops: np.ndarray, drift: float) -> np.ndarray:
    """Where the given drops land after falling through a gap in the scan, or -1."""
    out = np.full(len(drops), -1)
    if len(drops) == 0:
        return out
    tree = cKDTree(q[:, :2])
    for start in range(0, len(drops), 256):  # in blocks, to bound the memory
        block = drops[start : start + 256]
        near = tree.query_ball_point(q[block, :2], LANDING + GAP * drift)
        who = np.repeat(np.arange(len(block)), [len(c) for c in near])
        target = np.concatenate([np.asarray(c, dtype=np.int64) for c in near])
        fall = q[block[who], 2] - q[target, 2]
        side = np.hypot(*(q[target, :2] - q[block[who], :2]).T)
        ok = (fall > MIN_DROP) & (fall <= GAP) & (side <= LANDING + fall * drift)
        who, target, cost = who[ok], target[ok], (fall + 2.0 * side)[ok]
        order = np.lexsort((target, cost, who))
        who, target = who[order], target[order]
        drop, first = np.unique(who, return_index=True)
        out[start + drop] = target[first]
    return out


def require_clear_view(sf: StemFit, fit: FitParams) -> None:
    """
    A stem measured without its limb points must have been seen well enough on its own.

    :raises FitError: less than ``one_sided_arc`` of the circumference, or only a lower bound.
    """
    if sf.dbh_method == VISIBLE_WIDTH or sf.arc_coverage < fit.one_sided_arc:
        raise FitError(f"only {sf.arc_coverage:.0%} of the circumference seen without the limbs")


def lean_warning(fit: FitParams) -> str:
    """Why the cutoff may cost leaning trunks that ``max_tilt_deg`` allows ('' if it does not)."""
    limit = 90.0 - fit.max_tilt_deg
    if not fit.rain_retry or fit.rain_cutoff_deg <= limit:
        return ""
    return (
        f"limb cutoff angle {fit.rain_cutoff_deg:g}° may also remove leaning trunks: stems may lean "
        f"up to {fit.max_tilt_deg:g}° (max stem tilt), which needs a cutoff of {limit:g}° or less"
    )
