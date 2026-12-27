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
The fit stage: every cluster is fitted, checked against what stands around it, levelled on the
ground around it and turned into a ``TreeRecord``.
"""

from __future__ import annotations

import os
import time
from dataclasses import replace
from typing import Callable, Sequence

import numpy as np
from scipy.spatial import KDTree

from . import canopy, rain
from .errors import FitError
from .params import GroundParams
from .plugins import load_plugins, registry
from .preprocess.height_normalization import interpolate_ground_z
from .records import STATUS_FAILED, STATUS_OK, STATUS_WARNING, TreeRecord
from .results import dedupe_stems, summarize
from .structures import OverheadIndex
from .traits.dbh.robust_fit import FitParams, band_points, fit_stem, refit_params
from .utils import logger

ProgressFn = Callable[[float, str], None]

#: ``fit.follow_shaft``: share of the breast-height points that must lie on the circle, and of the
#: material above 2.5 m that must be a crown beside the shaft (``OverheadIndex.column_profile``)
SHAFT_MIN_INLIERS = 0.5
#: ... or this share, for a circle seen over ``SHAFT_CLEAR_ARC`` of its circumference: a trunk deep
#: in a shrub or among low branches
SHAFT_MIN_INLIERS_CLEAR = 0.1
SHAFT_CLEAR_ARC = 0.7
#: a stem thinner than ``post_max_dbh`` needs branches along this share of its shaft
#: (``PostCheck.attached``): lamp and sign posts among trees had up to 0.60, trees from 0.67
SHAFT_MIN_BRANCHES = 0.64
#: thinner stems (m) get no second look: a lamp deep in a crown and a sapling look the same
SHAFT_MIN_DBH = 0.12
SHAFT_MIN_CROWN = 0.5


def split_multi_stem(
    trees: dict[int, np.ndarray], fit: FitParams
) -> tuple[dict[int, np.ndarray], dict[int, int]]:
    """
    Split clusters that contain more than one stem at breast height.

    Instance segmentation can merge a small tree into a larger neighbour's cluster
    (seen at the default quickshift++ settings); fitting would then silently measure only
    the dominant stem. Here the cluster's breast-height band is clustered in XY with
    DBSCAN (``eps = fit.stem_gap``); every component with at least ``min_band_points``
    becomes its own stem, and the cluster's other points go to the nearest stem in XY.

    :return: (new trees dict, {new_id: parent_cluster_id}) - the largest stem keeps the
        original id; extra stems get ids above every existing id.
    """
    from sklearn.cluster import DBSCAN

    out: dict[int, np.ndarray] = {}
    parent: dict[int, int] = {}
    next_id = (max(trees) + 1) if trees else 0
    n_split = 0
    for tid, pts in sorted(trees.items()):
        in_band = np.abs(pts[:, 2] - fit.breast_height) <= fit.band_half_width
        band = pts[in_band]
        if len(band) < 2 * fit.min_band_points:
            out[tid] = pts
            continue
        # DBSCAN on 2 cm cells, not raw points: at 1 cm spacing every raw point has hundreds
        # of neighbours within stem_gap, and a 3 M-point field cluster took ~8 GB. Gaps of
        # stem_gap (default 15 cm) still separate stems at this resolution.
        cell = min(0.02, fit.stem_gap / 4)
        _, first, inverse = np.unique(
            np.floor(band[:, :2] / cell).astype(np.int64),
            axis=0,
            return_index=True,
            return_inverse=True,
        )
        cell_labels = DBSCAN(eps=fit.stem_gap, min_samples=2).fit_predict(band[first, :2])
        labels = cell_labels[inverse.ravel()]
        comps = [
            c for c in np.unique(labels) if c >= 0 and np.sum(labels == c) >= fit.min_band_points
        ]
        # require vertical continuity outside the breast-height band so isolated branch blobs
        # at breast height do not trigger spurious extra stems
        non_band = pts[~in_band]
        if len(non_band) >= 10 and len(comps) > 1:
            r_vert = max(0.35, 2.0 * fit.stem_gap)
            comps = [
                c
                for c in comps
                if np.sum(
                    np.hypot(
                        non_band[:, 0] - np.median(band[labels == c, 0]),
                        non_band[:, 1] - np.median(band[labels == c, 1]),
                    )
                    <= r_vert
                )
                >= 5
            ]
        if len(comps) <= 1:
            out[tid] = pts
            continue
        comps.sort(key=lambda c: -np.sum(labels == c))
        centers = np.array([np.median(band[labels == c, :2], axis=0) for c in comps])
        # every point of the cluster goes to the nearest stem centre in XY
        owner = KDTree(centers).query(pts[:, :2], workers=-1)[1]  # nearest stem centre in XY
        for rank in range(len(comps)):
            new_id = tid if rank == 0 else next_id
            if rank:
                next_id += 1
            out[new_id] = pts[owner == rank]
            parent[new_id] = tid
        n_split += 1
        logger.debug(f"cluster {tid}: {len(comps)} stems at breast height, split")
    if n_split:
        logger.info(
            f"split {n_split} clusters containing several stems -> {len(out) - len(trees)} extra stems"
        )
    return out, parent


def ground_offset(ground: np.ndarray, ground_tree, x: float, y: float, gz: float) -> float:
    """
    The ground level used for a stem (``gz``) minus the level of the ground around it: the
    plane fitted (least absolute deviations, so slopes are followed and outliers ignored)
    through the ground points within 3 m, evaluated at the stem. NaN with under 20 points.
    """
    idx = ground_tree.query_ball_point([x, y], 3.0)
    if len(idx) < 20:
        return float("nan")
    if len(idx) > 4000:
        idx = np.asarray(idx)[np.linspace(0, len(idx) - 1, 4000).astype(int)]
    g = ground[idx]
    A = np.c_[g[:, 0] - x, g[:, 1] - y, np.ones(len(g))]
    w = np.ones(len(g))
    for _ in range(5):  # iteratively reweighted: approximates the L1 plane
        coef, *_ = np.linalg.lstsq(A * w[:, None], g[:, 2] * w, rcond=None)
        w = 1.0 / np.sqrt(np.maximum(np.abs(g[:, 2] - A @ coef), 0.02))
    return float(gz - coef[2])


def ring_ground_level(ground: np.ndarray, ground_tree, x: float, y: float, radius: float) -> float:
    """
    Ground level at a trunk from the ground around it: the L1 plane through the ground points
    0.3 to 1 m outside its surface (to 1.5 m if they do not surround it), evaluated at its
    centre. The points nearest to a trunk lie on its root flare, not on the ground.
    NaN when the ground is seen on fewer than 5 of 8 sides.
    """
    for width in (1.0, 1.5):
        idx = np.sort(np.asarray(ground_tree.query_ball_point([x, y], radius + width), dtype=np.int64))
        g = ground[idx] - [x, y, 0.0]
        g = g[np.hypot(g[:, 0], g[:, 1]) > radius + 0.3]
        sides = np.unique(np.floor(np.arctan2(g[:, 1], g[:, 0]) / (np.pi / 4)).astype(int) % 8)
        if len(g) < 30 or len(sides) < 5:
            continue
        if len(g) > 4000:
            g = g[np.linspace(0, len(g) - 1, 4000).astype(int)]
        A = np.c_[g[:, :2], np.ones(len(g))]
        w = np.ones(len(g))
        for _ in range(5):
            coef, *_ = np.linalg.lstsq(A * w[:, None], g[:, 2] * w, rcond=None)
            w = 1.0 / np.sqrt(np.maximum(np.abs(g[:, 2] - A @ coef), 0.02))
        return float(coef[2])
    return float("nan")


def column_check(top: float, crown_share: float, dbh: float, fp: FitParams) -> tuple[str, str]:
    """
    ("pole" | "short" | "", message) when what is above a stem does not look like a tree's:
    a bare column (a pole, a dead snag, or a tall trunk whose crown is above the scanner's
    view) or a short object with a large DBH (a shrub, or a small tree whose crown starts
    below breast height). Thresholds are ``fp``'s ``pole_*``, ``short_*`` and
    ``flag_max_crown_share``; what happens is ``fp.pole_action`` / ``fp.short_action``.
    """
    if not (np.isfinite(top) and np.isfinite(crown_share)) or crown_share >= fp.flag_max_crown_share:
        return "", ""
    if top >= fp.pole_min_top:
        return "pole", (
            f"bare column to {top:.1f} m with almost nothing around it ({crown_share:.0%}): "
            "a pole or a dead snag? (or a tall trunk whose crown is above the scanner's view)"
        )
    if top < fp.short_max_top and dbh >= fp.short_min_dbh:
        return "short", (
            f"only {top:.1f} m tall for a {dbh * 100:.0f} cm DBH: a shrub, or a small tree's "
            "crown cut at breast height? (DBH probably not a trunk's)"
        )
    return "", ""


def column_flag(top: float, crown_share: float, dbh: float) -> str:
    """The message of :func:`column_check` with the default settings ("" if none)."""
    return column_check(top, crown_share, dbh, FitParams())[1]


def _street_object(overhead: OverheadIndex, sf, fit: FitParams) -> str:
    """Why an accepted fit is a post or a piece of a wall ("" if it is neither)."""
    if fit.reject_posts and sf.dbh < fit.post_max_dbh:
        post = overhead.bare_post(sf.center_x, sf.center_y, sf.radius)
        if post is not None and post.is_post():
            return (
                f"a post, not a trunk: a bare shaft that ends abruptly at {post.top:.1f} m "
                "(lamp, sign or signal post?)"
            )
    if fit.reject_walls and sf.arc_coverage < 0.5:
        share, length = overhead.wall(sf.center_x, sf.center_y, sf.radius)
        if share >= 0.35 and length >= 1.1:
            return (
                f"part of a wall: {share:.0%} of the material around it lies on one vertical "
                f"plane at least {length:.1f} m long"
            )
    return ""


def _match_hints(center_hints, trees, fit: FitParams) -> dict[int, tuple[float, float]]:
    """The canopy peak center within 2 m of each cluster, if there is one."""
    hints = np.asarray(center_hints, dtype=float) if center_hints is not None else np.empty((0, 2))
    if hints.ndim != 2 or hints.shape[1] != 2:
        raise ValueError(f"center_hints must have shape (N, 2), got {hints.shape}")
    hint_for: dict[int, tuple[float, float]] = {}
    if len(hints):
        for tid, pts in trees.items():
            center = np.median(pts[:, :2], axis=0)
            distances = np.linalg.norm(hints - center, axis=1)
            nearest = int(np.argmin(distances))
            if distances[nearest] <= 2.0:
                hint_for[tid] = tuple(float(v) for v in hints[nearest])
        logger.info(
            f"canopy peak center hints matched {len(hint_for)} of {len(trees)} stem clusters "
            "within 2 m"
            + ("" if fit.full_height_taper else "; not used, because full_height_taper is off")
        )
    return hint_for


class _StemFitter:
    """Fits single clusters. Shared by the worker threads, so it is not changed after it is made."""

    def __init__(
        self, ground, ground_tree, params: FitParams, gp: GroundParams, hint_for: dict,
        overhead: OverheadIndex | None = None,
    ):
        self.ground, self.ground_tree = ground, ground_tree
        self.params, self.gp, self.hint_for, self.overhead = params, gp, hint_for, overhead
        #: without the trunk checks, for ``_by_shaft``
        self.unchecked = replace(params, reject_non_stems=False)

    def ground_z(self, x: float, y: float) -> float:
        return float(
            interpolate_ground_z(
                self.ground, np.array([[x, y]]), k=self.gp.idw_k, p=self.gp.idw_p, rmax=self.gp.idw_rmax,
                kdtree=self.ground_tree,
            )[0]
        )

    def _ground_lift(self, sf) -> float:
        """How far the terrain model lies above the ground around this trunk (m)."""
        x, y = sf.center_x, sf.center_y
        lift = self.ground_z(x, y) - ring_ground_level(self.ground, self.ground_tree, x, y, sf.radius)
        # a larger step is a ditch, a wall or a hole: ground_check_tolerance deals with it
        return lift if np.isfinite(lift) and 0.005 < abs(lift) <= 0.5 else 0.0

    def _measure(self, tid, pts, params: FitParams | None = None):
        """The stem fit, repeated above the ground around the trunk: (fit, lift, first circle)."""
        params = params or self.params
        hint = self.hint_for.get(tid)
        sf = fit_stem(pts, params, seed_offset=tid, center_hint=hint)
        first = (sf.center_x, sf.center_y, sf.radius)
        lift = self._ground_lift(sf) if params.trunk_ground_ring else 0.0
        if lift:
            shifted = pts.copy()
            shifted[:, 2] += lift
            try:
                sf = fit_stem(shifted, refit_params(sf, params), seed_offset=tid, center_hint=hint)
            except FitError as exc:
                logger.debug(f"tree {tid}: kept the fit above the unlevelled ground: {exc}")
                lift = 0.0
        return sf, lift, first

    def _by_shaft(self, tid, pts):
        """
        Second look at a cluster that failed the trunk checks: (fit, lift, first circle) or None.

        Those checks judge the cluster, which may be sparse, cut off low, or share its points
        with a shrub or a low crown. The trunk itself can still be plain: a circle seen from
        enough sides that goes on as a hollow shaft up to a crown.
        """
        fit, overhead = self.params, self.overhead
        if not (fit.follow_shaft and fit.reject_non_stems) or fit.full_height_taper or overhead is None:
            return None
        try:
            sf, lift, first = self._measure(tid, pts, self.unchecked)
            rain.require_clear_view(sf, fit)
        except FitError as exc:
            logger.debug(f"tree {tid}: no trunk to follow either: {exc}")
            return None
        clear = sf.arc_coverage >= SHAFT_CLEAR_ARC
        if sf.inlier_ratio < (SHAFT_MIN_INLIERS_CLEAR if clear else SHAFT_MIN_INLIERS):
            return None
        x, y = sf.center_x, sf.center_y
        shaft = overhead.shaft(x, y, sf.axis, sf.radius, fit.breast_height)
        crown = overhead.column_profile(x, y, sf.radius)[1]
        if shaft is None or not shaft.is_trunk() or not crown >= SHAFT_MIN_CROWN:
            return None
        if fit.reject_posts and sf.dbh < SHAFT_MIN_DBH:
            return None
        if fit.reject_posts and sf.dbh < fit.post_max_dbh:
            # stricter than the post check: a lamp inside another tree's crown is not one there
            post = overhead.bare_post(x, y, sf.radius)
            if post is None or post.attached < SHAFT_MIN_BRANCHES:
                return None
        return sf, lift, first

    def _without_limbs(self, tid, pts):
        """Second try for a rejected cluster: (fit, lift, first circle, trunk points) or None."""
        # removing points cannot help a cluster that has too few of them at breast height
        if len(band_points(pts, self.params)) < self.params.min_band_points:
            return None
        try:
            keep = rain.trunk_points(pts, self.params.rain_cutoff_deg)
            if keep.all():
                return None
            sf, lift, first = self._measure(tid, pts[keep])
            rain.require_clear_view(sf, self.params)
        except FitError as exc:
            logger.debug(f"tree {tid}: also rejected without its limb points: {exc}")
            return None
        except Exception:  # an extra try must not replace the reason of the first one
            logger.exception(f"tree {tid}: unexpected error during limb removal")
            return None
        return sf, lift, first, keep

    def fit(self, item):
        """
        (fit or None, why it was rejected at first, ground lift, first circle, trunk points).
        A fit with a reason comes from a second try: by its shaft, or, with trunk points,
        without its limbs.
        """
        tid, pts = item
        try:
            try:
                sf, lift, first = self._measure(tid, pts)
                return sf, "", lift, first, None
            except FitError as exc:
                reason = str(exc)
            followed = self._by_shaft(tid, pts)
            if followed is not None:
                sf, lift, first = followed
                return sf, reason, lift, first, None
            retry = self._without_limbs(tid, pts) if self.params.rain_retry else None
            if retry is None:
                return None, reason, 0.0, None, None
            sf, lift, first, keep = retry
            return sf, reason, lift, first, keep
        except Exception as exc:  # unexpected numeric failure: log with traceback, keep going
            logger.exception(f"tree {tid}: unexpected error during fit")
            return None, f"internal error: {type(exc).__name__}: {exc}", 0.0, None, None

    def relevel(self, tid, pts, sf, off, trunk, followed=False):
        """The fit ``off`` m above the used ground level, on the plane around the stem."""
        shifted = pts.copy()
        shifted[:, 2] += off  # shift from biased gz to local 3 m L1 plane (gz - off)
        sf = fit_stem(
            shifted if trunk is None else shifted[trunk],
            refit_params(sf, self.unchecked if followed else self.params),
            seed_offset=tid, center_hint=self.hint_for.get(tid),
        )
        if trunk is not None:
            rain.require_clear_view(sf, self.params)
        return sf


def _run_fits(fitter: _StemFitter, items, workers: int | None, progress: ProgressFn | None) -> list:
    """The fit of every cluster, in the order of ``items``."""
    n = len(items)
    # the fits are independent and spend their time in numpy (which releases the GIL)
    n_workers = max(1, min(workers or 8, os.cpu_count() or 1, n or 1))
    if n_workers > 1:
        from concurrent.futures import ThreadPoolExecutor

        with ThreadPoolExecutor(n_workers) as pool:
            fits = []
            for i, res in enumerate(pool.map(fitter.fit, items)):
                fits.append(res)
                if progress:
                    progress(i / max(n, 1), f"fitting trees ({i + 1}/{n})")
    else:
        fits = []
        for i, item in enumerate(items):
            if progress:
                progress(i / max(n, 1), f"fitting tree {item[0]} ({i + 1}/{n})")
            fits.append(fitter.fit(item))
    return fits


def _check_surroundings(tid, sf, first, overhead: OverheadIndex | None, fit: FitParams):
    """
    What stands around and above an accepted fit: a roof, a post, a wall, a bare column.

    Judged at the ``first`` fit's circle: a few cm flip borderline roofs otherwise. Adds a
    warning to ``sf`` when a finding is only flagged.

    :return: (why it is rejected or "", whether it is a post or wall, column profile)
    """
    column = (float("nan"), float("nan"))
    if overhead is None or not fit.reject_non_stems:
        return "", False, column
    if fit.reject_roof_posts:
        rc = overhead.roof(*first, fit.breast_height + 0.5, seed=tid)
        if rc is not None:
            logger.debug(
                f"tree {tid}: roof check layer {rc.layer_fraction:.2f} span {rc.span:.2f} "
                f"at {rc.plane_height:.1f} m"
            )
            if rc.is_roof(fit.roof_layer_fraction, fit.roof_min_span):
                reason = (
                    f"under a roof: {rc.layer_fraction:.0%} of the material around "
                    f"{rc.plane_height:.1f} m above it lies on one smooth plane "
                    "(a post of a shed, carport or pole barn?)"
                )
                if not (fit.follow_shaft and sf.dbh >= SHAFT_MIN_DBH) or not overhead.goes_through(
                    sf.center_x, sf.center_y, sf.axis, sf.radius, fit.breast_height, rc.plane_height
                ):
                    return reason, False, column
                sf.through_layer = reason
    reason = _street_object(overhead, sf, fit)
    if reason:
        return reason, True, column
    column = overhead.column_profile(*first)
    kind, msg = column_check(column[0], column[1], sf.dbh, fit)
    action = {"pole": fit.pole_action, "short": fit.short_action}.get(kind, "off")
    if action == "reject":
        return "rejected: " + msg, False, column
    if action == "flag":
        sf.warnings.append(msg)
    return "", False, column


def _level_on_ground(rec: TreeRecord, sf, pts, trunk, fitter: _StemFitter, followed: bool):
    """
    Compare the ground level used with the plane around the stem; beyond
    ``ground_check_tolerance`` fit again on that plane or warn. Returns the fit to use.
    """
    fit, gz = fitter.params, rec.ground_z
    off = ground_offset(fitter.ground, fitter.ground_tree, rec.x, rec.y, gz)
    rec.extra["ground_offset_m"] = round(off, 2) if np.isfinite(off) else ""
    tol = fit.ground_check_tolerance
    if not (tol > 0 and np.isfinite(off) and abs(off) > tol):
        return sf
    if fit.correct_ground_offset:
        try:
            sf = fitter.relevel(rec.tree_id, pts, sf, off, trunk, followed)
            rec.ground_z = gz - off
            rec.bh_elevation = rec.ground_z + fit.breast_height
            rec.x, rec.y = sf.center_x, sf.center_y
            sf.notes.append(f"ground corrected by {-off:+.2f} m to local 3 m plane")
            return sf
        except FitError:
            pass
    sf.warnings.append(
        f"ground under this stem is {abs(off):.1f} m {'below' if off < 0 else 'above'} "
        "the ground around it (within 3 m): breast height, and so the DBH, may be "
        "taken at the wrong level"
    )
    return sf


def _fill_record(rec: TreeRecord, sf, column, overhead, fit: FitParams, metric_objs) -> None:
    """Copy the measurement into the record and run the metric plugins."""
    rec.status = STATUS_WARNING if sf.warnings else STATUS_OK
    rec.dbh, rec.dbh_se, rec.view_sd = sf.dbh, sf.dbh_se, sf.view_sd
    rec.ci_low, rec.ci_high = sf.ci_low, sf.ci_high
    rec.confidence, rec.ci_method = sf.confidence, sf.ci_method
    rec.n_band_points, rec.inlier_ratio, rec.rmse = (
        sf.n_band_points,
        sf.inlier_ratio,
        sf.rmse,
    )
    rec.arc_coverage, rec.max_gap_deg, rec.tilt_deg = (
        sf.arc_coverage,
        sf.max_gap_deg,
        sf.tilt_deg,
    )
    rec.axis = sf.axis
    rec.band_half_width = sf.band_half_width
    rec.dbh_method = sf.dbh_method
    rec.extra["large_tree"] = "yes" if sf.dbh >= fit.large_tree_dbh else "no"
    if fit.dbh_offset:
        rec.extra["dbh_offset_cm"] = round(fit.dbh_offset * 100, 2)
    if overhead is not None:
        vh = overhead.visible_height(sf.center_x, sf.center_y, sf.radius)
        rec.extra["visible_height_m"] = round(vh, 2) if np.isfinite(vh) else ""
        share = column[1]
        rec.extra["crown_share"] = round(share, 2) if np.isfinite(share) else ""
    rec.message = "; ".join(sf.warnings + sf.notes)
    for m in metric_objs:
        try:
            values = m.compute(rec)
            missing = set(m.columns) - set(values)
            if missing:
                raise ValueError(f"did not return columns {sorted(missing)}")
            rec.extra.update({k: values[k] for k in m.columns})
        except Exception as exc:  # a broken metric plugin must not lose the tree
            logger.warning(
                f"metric '{m.name}' failed on tree {rec.tree_id}: {type(exc).__name__}: {exc}"
            )


def fit_trees(
    trees: dict[int, np.ndarray],
    ground: np.ndarray,
    fit: FitParams,
    ground_params: GroundParams | None = None,
    metrics: Sequence[str] | None = None,
    progress: ProgressFn | None = None,
    keep_points: bool = True,
    overhead: OverheadIndex | None = None,
    workers: int | None = None,
    center_hints: np.ndarray | None = None,
) -> list[TreeRecord]:
    """
    Fit every tree. One tree failing never aborts the run: its record gets
    ``status='failed'`` and the reason in ``message``.

    :param workers: threads for the stem fits (None = up to 8, one per core). Each tree has
        its own random stream (seeded by its id), so the results do not depend on it.

    :param overhead: the height-normalized cloud above the stems (``OverheadIndex``); with
        it, posts under a roof are rejected (``fit.reject_roof_posts``).

    :param metrics: names of metric plugins to run (None = all registered).

    :param center_hints: (N, 2) canopy peak centers. They seed the full-height tapered fit
        (``fit.full_height_taper``) of a cluster within 2 m; the breast-height fit ignores them.
    """
    gp = ground_params or GroundParams()
    load_plugins()
    metric_objs = [
        registry.metrics[m] for m in (metrics if metrics is not None else sorted(registry.metrics))
    ]
    ground_tree = KDTree(ground[:, :2])
    parents: dict[int, int] = {}
    if fit.split_stems:
        trees, parents = split_multi_stem(trees, fit)
    fitter = _StemFitter(ground, ground_tree, fit, gp, _match_hints(center_hints, trees, fit), overhead)
    records: list[TreeRecord] = []
    t0 = time.perf_counter()
    items = sorted(trees.items())
    fits = _run_fits(fitter, items, workers, progress)

    for (tid, pts), (sf, reason, lift, first, trunk) in zip(items, fits):
        second_try = sf is not None and bool(reason)
        followed = second_try and trunk is None
        rejected_at_first = reason if second_try else ""
        if lift:  # heights above the ground around the trunk
            pts = pts.copy()
            pts[:, 2] += lift
        # provisional position: centroid of band points (or all points)
        band = pts[np.abs(pts[:, 2] - fit.breast_height) <= fit.band_half_width]
        ref = band if len(band) else pts
        cx, cy = float(np.median(ref[:, 0])), float(np.median(ref[:, 1]))
        if sf is not None:
            cx, cy = sf.center_x, sf.center_y
        street, column = False, (float("nan"), float("nan"))
        if sf is not None:
            found, street, column = _check_surroundings(tid, sf, first, overhead, fit)
            if found:
                reason, sf = found, None

        gz = fitter.ground_z(cx, cy) - lift
        rec = TreeRecord(
            tree_id=tid,
            status=STATUS_FAILED,
            x=cx,
            y=cy,
            ground_z=gz,
            breast_height=fit.breast_height,
            bh_elevation=gz + fit.breast_height,
            n_points=int(len(pts)),
            n_band_points=int(len(band)),
            points=pts if keep_points else None,
            point_ground=(
                interpolate_ground_z(
                    ground, pts, k=gp.idw_k, p=gp.idw_p, rmax=gp.idw_rmax, kdtree=ground_tree
                )
                - lift
                if keep_points
                else None
            ),
        )
        rec.extra["cluster_id"] = parents.get(tid, tid)
        if sf is not None:
            through = sf.through_layer
            sf = _level_on_ground(rec, sf, pts, trunk, fitter, followed)
            if through:
                rec.extra["shaft_followed"] = "yes"
                sf.warnings.insert(
                    0, f"kept because its trunk goes on above that layer; the roof check said: {through}"
                )
        if second_try:
            if sf is None:  # the second try ended as a post, a wall or a roof: still rejected
                logger.debug(f"tree {tid}: rejected at the second try too: {reason}")
                reason, street = rejected_at_first, False
            elif followed:  # by its shaft
                rec.extra["shaft_followed"] = "yes"
                sf.warnings.insert(
                    0,
                    "kept because its trunk goes on above breast height as a clean, hollow shaft "
                    f"up to a crown; rejected at first: {rejected_at_first}",
                )
            else:
                rec.extra["rain_filtered"] = "yes"
                sf.warnings.insert(
                    0,
                    f"recovered by removing limb points (flatter than {fit.rain_cutoff_deg:g} deg, "
                    f"{1.0 - trunk.mean():.0%} of its points); rejected at first: "
                    f"{rejected_at_first}",
                )
        if sf is None and not street and parents.get(tid, tid) != tid:
            # an extra stem split off a cluster that does not fit is a branch/clutter fragment;
            # one that fits but looks like a post or wall stays in the list for review
            logger.debug(f"split stem {tid} (cluster {parents[tid]}) dropped: {reason}")
            continue
        if sf is None:
            rec.message = reason
            logger.debug(f"tree {tid}: failed - {reason}")
        else:
            _fill_record(rec, sf, column, overhead, fit, metric_objs)
        records.append(rec)
    if progress:
        progress(1.0, "fitting done")
    records = dedupe_stems(records)
    if fit.canopy_fallback and fit.reject_non_stems and overhead is not None:
        records = canopy.keep_crowned(records, overhead, fit.canopy_min_height)
    s = summarize(records)
    logger.info(
        f"fitted {s['ok']} ok, {s['warning']} with warnings, {s['canopy']} from the canopy "
        f"only, {s['failed']} failed of {s['total']} instances in {time.perf_counter() - t0:.1f}s"
    )
    n_shaft = sum(r.fitted and "shaft_followed" in r.extra for r in records)
    if n_shaft:
        logger.info(f"{n_shaft} rejected clusters kept by their shaft; review them (shaft_followed)")
    if fit.rain_retry:
        n_rain = sum(r.fitted and "rain_filtered" in r.extra for r in records)
        logger.info(f"limb removal recovered {n_rain} rejected clusters; review them (rain_filtered)")
    return records
