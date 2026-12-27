"""
Trunk diameter estimated from a tree's height and crown diameter, for trees whose trunk was not
seen. An estimate from other trees, never a measurement: the range is about 0.4 to 2.4 times the
value, so it is kept out of DBH and basal-area totals, calibration and the matching of runs.

Global equation of Jucker et al. 2017, "Allometric equations for integrating remote sensing
imagery into forest monitoring programmes", Global Change Biology 23:177-190,
doi:10.1111/gcb.13388, Eq. 6 (108,753 trees). On its validation trees the logarithm of the
diameter scattered by 0.45 (1 sd), with a mean bias of -1.2 %.
"""

from __future__ import annotations

import math
from dataclasses import dataclass

import numpy as np

METHOD = "canopy allometry (estimate)"
CI_METHOD = "spread of the equation"
CONFIDENCE = 0.95

A, B = 0.557, 0.809  # D [cm] = A (H CD)^B, H and CD in metres
CORRECTION = math.exp(0.056**2 / 2)  # printed with the equation
LOG_SD = 0.45  # of single trees about the equation
_FACTOR = math.exp(1.959964 * LOG_SD)

MAX_RADIUS = 10.0  # m, how far a crown is followed
MAX_GAP = 1.0  # m without points that ends a crown
SECTORS = 16


@dataclass(frozen=True)
class DbhEstimate:
    """Lengths in metres."""

    dbh: float
    low: float
    high: float
    height: float
    crown_diameter: float


def estimate(height: float, crown_diameter: float) -> DbhEstimate | None:
    """DBH from height and crown diameter (m), with its 95 % range; None for unusable input."""
    if not (math.isfinite(height) and math.isfinite(crown_diameter)):
        return None
    if height <= 1.3 or crown_diameter <= 0:
        return None
    d = A * (height * crown_diameter) ** B * CORRECTION / 100.0
    return DbhEstimate(d, d / _FACTOR, d * _FACTOR, float(height), float(crown_diameter))


def footprint_diameter(points: np.ndarray) -> float:
    """
    Diameter (m) of the circle with the area of the points' outline from above (convex hull);
    NaN for fewer than three points or points on a line. For a crown that is already separated.
    """
    from scipy.spatial import ConvexHull, QhullError

    xy = np.asarray(points, dtype=float)[:, :2]
    if len(xy) < 3:
        return math.nan
    try:
        return 2.0 * math.sqrt(ConvexHull(xy - xy.mean(axis=0)).volume / math.pi)  # volume = area
    except QhullError:
        return math.nan


def crown_spread(points: np.ndarray, x: float, y: float, others: np.ndarray | None = None) -> float:
    """
    Crown diameter (m) around (x, y) in a canopy that is not separated into trees: twice the
    median distance, over 16 directions, to which the canopy continues without a gap over 1 m.
    A direction stops halfway to any of the ``others`` (N, 2), and at ``MAX_RADIUS``.
    """
    p = np.asarray(points, dtype=float)[:, :2] - (x, y)
    d = np.hypot(p[:, 0], p[:, 1])
    keep = d <= MAX_RADIUS
    if others is not None and len(others):
        o = np.asarray(others, dtype=float)[:, :2] - (x, y)
        o = o[np.hypot(o[:, 0], o[:, 1]) > 1e-6]
        for ox, oy in o[np.hypot(o[:, 0], o[:, 1]) < 2 * MAX_RADIUS]:
            keep &= p[:, 0] * ox + p[:, 1] * oy <= (ox * ox + oy * oy) / 2
    p, d = p[keep], d[keep]
    if not len(p):
        return math.nan
    sector = np.floor((np.arctan2(p[:, 1], p[:, 0]) / (2 * math.pi) + 0.5) * SECTORS).astype(int)
    sector = np.minimum(sector, SECTORS - 1)
    reach = np.zeros(SECTORS)
    for s in range(SECTORS):
        r = np.unique(np.round(np.sort(d[sector == s]), 2))
        gaps = np.flatnonzero(np.diff(np.r_[0.0, r]) > MAX_GAP)
        r = r[: gaps[0]] if gaps.size else r
        reach[s] = r[-1] if r.size else 0.0
    return 2.0 * float(np.median(reach))
