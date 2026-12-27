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
"""Geometry of a fitted stem: distances, angles and coverage of a cylinder ``theta`` (see robust_fit)."""

from __future__ import annotations

from typing import TYPE_CHECKING

import numpy as np

if TYPE_CHECKING:
    from .robust_fit import FitParams


def direction(a: float, b: float) -> np.ndarray:
    w = np.array([a, b, 1.0])
    return w / np.linalg.norm(w)


def residuals(theta: np.ndarray, points: np.ndarray, z_ref: float) -> np.ndarray:
    """
    Signed point-to-surface distances (m). Positive = outside the surface.

    ``theta`` is [x0, y0, a, b, r], or [x0, y0, a, b, r, s] for a tapered stem whose radius
    changes linearly with height: r(z) = r + s * (z - z_ref). ``r`` is always the radius at
    ``z_ref`` (breast height), so DBH stays the diameter at breast height.
    """
    x0, y0, a, b, r = theta[:5]
    d = direction(a, b)
    v = points - np.array([x0, y0, z_ref])
    along = v @ d
    perp = v - along[:, None] * d
    rad = r + theta[5] * (points[:, 2] - z_ref) if len(theta) > 5 else r
    return np.linalg.norm(perp, axis=1) - rad


def jacobian(theta: np.ndarray, points: np.ndarray, z_ref: float) -> np.ndarray:
    """Analytic d(residual)/d(theta), shape (N, len(theta))."""
    x0, y0, a, b = theta[:4]
    w = np.array([a, b, 1.0])
    w_norm = np.linalg.norm(w)
    d = w / w_norm
    v = points - np.array([x0, y0, z_ref])
    along = v @ d
    perp = v - along[:, None] * d
    rho = np.maximum(np.linalg.norm(perp, axis=1), 1e-12)
    n_hat = perp / rho[:, None]
    J = np.empty((len(points), len(theta)))
    J[:, 0] = -n_hat[:, 0]
    J[:, 1] = -n_hat[:, 1]
    J[:, 2] = -along * n_hat[:, 0] / w_norm
    J[:, 3] = -along * n_hat[:, 1] / w_norm
    J[:, 4] = -1.0
    if len(theta) > 5:
        J[:, 5] = -(points[:, 2] - z_ref)
    return J


def sector_ids(theta: np.ndarray, points: np.ndarray, z_ref: float, n_sectors: int) -> np.ndarray:
    ang = surface_angles(theta, points, z_ref)
    return np.floor((ang + np.pi) / (2 * np.pi) * n_sectors).astype(int) % n_sectors


def surface_angles(theta: np.ndarray, points: np.ndarray, z_ref: float) -> np.ndarray:
    x0, y0, a, b = theta[:4]
    d = direction(a, b)
    # orthonormal basis (u1, u2) of the plane perpendicular to the axis
    ref = np.array([1.0, 0.0, 0.0]) if abs(d[0]) < 0.9 else np.array([0.0, 1.0, 0.0])
    u1 = np.cross(d, ref)
    u1 /= np.linalg.norm(u1)
    u2 = np.cross(d, u1)
    v = points - np.array([x0, y0, z_ref])
    return np.arctan2(v @ u2, v @ u1)


def arc_coverage(angles: np.ndarray) -> tuple[float, float]:
    """
    Fraction of the circumference that was seen, and the largest empty gap in degrees.

    A gap counts as *unseen* only if it is wider than the gaps that randomly placed points
    leave anyway. For n points spread over a full circle the widest such gap is about
    360 * (ln n + 0.58) / n degrees, so the tolerance is 360 * (ln n + 1) / n, kept between
    10 and 60 degrees. Counting occupied 10-degree slices instead would call a sparse stem
    seen all round (30 points: about 56 % of slices hit) "seen from one side".
    Every large gap is subtracted, so a stem seen from two opposite sides scores about 50 %.
    """
    n = len(angles)
    if n == 0:
        return 0.0, 360.0
    a = np.sort(np.degrees(np.asarray(angles, dtype=float)))
    gaps = np.diff(np.concatenate([a, [a[0] + 360.0]]))
    tol = float(np.clip(360.0 * (np.log(max(n, 2)) + 1.0) / n, 10.0, 60.0))
    unseen = float(gaps[gaps > tol].sum())
    return float(np.clip(1.0 - unseen / 360.0, 0.0, 1.0)), float(gaps.max())


def band_points(points: np.ndarray, params: FitParams) -> np.ndarray:
    z = points[:, 2]
    mask = np.abs(z - params.breast_height) <= params.band_half_width
    return points[mask]
