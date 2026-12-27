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
"""
Whether a fitted stem looks like a trunk (``FitParams.reject_non_stems``): the measures and the
limits they are held to. The checks raise ``FitError`` with every reason found.
"""

from __future__ import annotations

from typing import TYPE_CHECKING

import numpy as np

from ...errors import FitError
from .stem_geometry import residuals

if TYPE_CHECKING:
    from .robust_fit import FitParams


def trunk_features(
    theta: np.ndarray, points: np.ndarray, params: FitParams
) -> tuple[float, float, float]:
    """
    How trunk-like a fitted cluster is, from all its height-normalized points.

    The check zone runs from 1.0 m up to where the crown begins (the first 10 cm slice above
    breast height + 0.3 m in which fewer than ``crown_slice_dominance`` of the points lie on
    the trunk surface), or ``stem_check_top`` if no crown starts below it. A vehicle- or
    backpack-mounted lidar sees the underside of a low crown as a dense flat layer; counting
    it as "not trunk" rejected real trees with crowns from about 2 m.

    - dominance: share of points in the zone lying on the fitted surface
      (within max(5 cm, 30 % of the radius)); shrubs, walls and foliage spread far beyond it.
    - continuity: share of 10 cm slices of the zone holding at least max(5, 1 % of the zone's
      surface points) surface points, and the trunk must reach the top of the zone. Low
      shrubs, stumps and short posts stop below breast height + 0.3 m.
    - interior: share of breast-height points inside 60 % of the radius. Scanned from
      outside, a trunk is hollow; a foliage or shrub blob is filled.
    """
    r = float(theta[4])
    e = residuals(theta, points, params.breast_height)  # signed distance to the surface
    z = points[:, 2]
    near = np.abs(e) < max(0.05, 0.3 * r)
    top_cap = max(params.stem_check_top, params.breast_height + 0.5)
    min_top = params.breast_height + 0.3
    zone_top = top_cap
    for lo in np.arange(1.0, top_cap - 1e-9, 0.1):
        if lo + 0.1 <= min_top + 1e-9:
            continue
        m = (z >= lo) & (z < lo + 0.1)
        if m.sum() >= 20 and near[m].mean() < params.crown_slice_dominance:
            zone_top = float(lo)  # the crown starts here
            break
    zone = (z >= 1.0) & (z <= zone_top)
    if not zone.any():
        return 0.0, 0.0, 1.0
    dominance = float(near[zone].mean())
    surf_z = z[near & zone]
    need = max(5, int(0.01 * len(surf_z)))
    edges = np.arange(1.0, zone_top + 1e-9, 0.1)
    counts = np.histogram(surf_z, bins=edges)[0] if len(edges) > 1 else np.array([len(surf_z)])
    if counts.any():
        # a sparse trunk (about 10 surface points per slice) cannot show 5 in every slice by
        # chance; ask for 30 % of its typical slice instead, never under 3 (stumps and posts
        # still fail: their slices above the top are empty, and the trunk must reach the top)
        need = max(3, min(need, int(0.3 * np.median(counts[counts > 0]))))
    continuity = float(np.mean(counts >= need))
    if len(counts) and counts[-1] < need:  # the trunk must reach the top of the zone
        continuity = min(continuity, max(0.0, params.min_stem_continuity - 0.01))
    band = np.abs(z - params.breast_height) <= params.band_half_width
    interior = float(np.mean(e[band] < -0.4 * r)) if band.any() else 1.0
    return dominance, continuity, interior


#: in the message of a stem rejected by ``min_surface_density``
TOO_SPARSE = "points per m^2 on the seen trunk surface"
#: ``is_clear_trunk``: points per m^2 of seen surface that even a clear trunk must have
SPARSE_MIN_DENSITY = 80.0
#: ... points inside 60 % of the radius, and just outside the surface, per m^2 of the cross
#: section, relative to the points on the surface
SPARSE_MAX_INSIDE = 0.25
SPARSE_MAX_OUTSIDE = 0.5


def is_clear_trunk(
    theta: np.ndarray, points: np.ndarray, coverage: float, density: float, params: FitParams
) -> bool:
    """
    Whether a sparsely scanned object is plainly a trunk: wide, seen over ``one_sided_arc`` or
    more, hollow, with little just outside its surface, and with at least 5 surface points in
    ``min_stem_continuity`` of the 10 cm slices between 1 and 2.5 m.

    ``min_surface_density`` guards against scattered leaves fitted with a big circle. Those fill
    the inside and the surroundings, which a trunk does not. On a thin trunk the scan noise
    fills the inside as well, so this cannot be judged (hence ``sparse_trunk_min_dbh``).
    """
    r = float(theta[4])
    if not params.sparse_trunk_min_dbh or 2.0 * r < params.sparse_trunk_min_dbh:
        return False
    if coverage < params.one_sided_arc or density < SPARSE_MIN_DENSITY:
        return False
    e = residuals(theta, points, params.breast_height)
    z, tol = points[:, 2], params.inlier_tolerance
    band, on = np.abs(z - params.breast_height) <= params.band_half_width, np.abs(e) < tol
    surface = np.sum(band & on) / (4.0 * r * tol)  # all per area of the cross section / pi
    inside = np.sum(band & (e < -0.4 * r)) / (0.6 * r) ** 2
    outside = np.sum(band & (e > 0.03) & (e < 0.07)) / ((r + 0.07) ** 2 - (r + 0.03) ** 2)
    if inside > SPARSE_MAX_INSIDE * surface or outside > SPARSE_MAX_OUTSIDE * surface:
        return False
    slices = np.histogram(z[on], bins=np.linspace(1.0, 2.5, 16))[0]
    return bool(np.mean(slices >= 5) >= params.min_stem_continuity)


def check_shape(
    points: np.ndarray,
    dominance: float,
    continuity: float,
    interior: float,
    short_arc: bool,
    params: FitParams,
) -> None:
    """The :func:`trunk_features` and the height, against their limits."""
    problems = []
    if dominance < params.min_stem_dominance:
        problems.append(
            f"only {dominance:.0%} of points between 1 m and the crown lie on the trunk surface"
        )
    if continuity < params.min_stem_continuity:
        problems.append(
            f"trunk surface continuous over only {continuity:.0%} of the height between 1 m and the crown"
        )
    # on a short arc "inside" is as undetermined as the circle (blobs fail the other checks)
    if interior > params.max_interior_fraction and not short_arc:
        problems.append(
            f"{interior:.0%} of breast-height points fill the inside (foliage or shrub?)"
        )
    top = float(np.percentile(points[:, 2], 95))
    if top < params.breast_height + params.min_top_above_breast_height:
        problems.append(
            f"only reaches {top:.1f} m (needs {params.breast_height + params.min_top_above_breast_height:.1f} m; low shrub or stump?)"
        )
    if problems:
        raise FitError("not trunk-like: " + "; ".join(problems))


def seen_surface_density(n_inliers: int, coverage: float, r: float, params: FitParams) -> float:
    """Points per m^2 of the part of the trunk surface that was seen in the band."""
    seen_area = max(coverage, 0.05) * np.pi * 2.0 * r * 2.0 * params.band_half_width
    return float(n_inliers) / seen_area


def required_density(band: np.ndarray, params: FitParams) -> float:
    """``min_surface_density``, lowered to the scan's own density if that is asked for."""
    needed = params.min_surface_density
    if params.adaptive_surface_density and len(band) >= 3 and needed > 0:
        from scipy.spatial import cKDTree

        spacing = cKDTree(band[:, :3]).query(band[:, :3], k=2, workers=1)[0][:, 1]
        spacing = spacing[np.isfinite(spacing) & (spacing > 1e-6)]
        if len(spacing):
            local_density = 1.0 / float(np.median(spacing)) ** 2
            needed = max(0.25 * needed, min(needed, local_density))
    return needed


def check_surface(
    theta: np.ndarray,
    points: np.ndarray,
    params: FitParams,
    *,
    coverage: float,
    inlier_ratio: float,
    density: float,
    needed: float,
    full_height: bool,
) -> bool:
    """How well the seen surface is covered. True for a trunk kept by the sparse trunk rule."""
    problems = []
    sparse = False
    if density < needed:
        sparse = not full_height and is_clear_trunk(
            theta, points, coverage, density, params
        )
    if density < needed and not sparse:
        problems.append(
            f"only {density:.0f} {TOO_SPARSE} "
            f"(need {needed:g}; sparse scatter?)"
        )
    if inlier_ratio < params.min_trunk_inlier_ratio:
        problems.append(
            f"only {inlier_ratio:.0%} of breast-height points on the fitted surface"
        )
    if coverage < params.one_sided_arc and inlier_ratio < params.min_one_sided_inlier_ratio:
        # most breast-height points are off the arc: clutter, a structure or several stems,
        # so neither the circle nor the strip's width says anything about a trunk
        problems.append(
            f"seen from one side ({coverage:.0%}) with only {inlier_ratio:.0%} of breast-height "
            "points on the circle (foliage, a structure or several stems?)"
        )
    if problems:
        raise FitError("not trunk-like: " + "; ".join(problems))
    return sparse
