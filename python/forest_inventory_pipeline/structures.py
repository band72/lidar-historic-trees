"""
Telling roof posts from trees by what is above them.

A post of a shed, carport or pole barn passes every trunk check: it is round, hollow to the
scanner, continuous and tall enough. What differs is overhead. A roof is one smooth sheet: at
3 cm tolerance, 30-60 % of the material within 1.5 m above a post lies on a single plane that
spans most of that area. Crowns are never that smooth (2-6 % on the 2022-03-08 drive), even
when a vehicle lidar sees only their underside. Coarser tests (10 cm voxels, layer thickness)
did not separate the two on real data.
"""

from __future__ import annotations

from dataclasses import dataclass

import numpy as np
from scipy.spatial import cKDTree

#: thinning of the overhead cloud; points keep their real coordinates, so 3 cm planes survive
VOXEL = 0.05
RADIUS = 1.5
#: roofs are looked for below this height (m); crowns higher up only dilute the plane search
ROOF_TOP = 8.0
#: plane hypotheses per stem; enough that a borderline post settles on its best plane
ROOF_TRIES = 800


@dataclass(frozen=True)
class RoofCheck:
    plane_fraction: float  # share of the overhead points on the best smooth plane
    span: float  # share of the disc around the stem the plane covers
    above_fraction: float  # share of overhead points > 0.5 m above the plane (a crown)
    plane_height: float  # median height of the plane above ground (m)
    #: share of the points within 0.5 m of the plane that lie on it (3 cm): a roof is nearly
    #: all of its layer, foliage never is. Unlike plane_fraction it is not diluted by a crown
    #: hanging over the roof.
    layer_fraction: float = 0.0

    def is_roof(self, min_fraction: float, min_span: float) -> bool:
        return self.layer_fraction >= min_fraction and self.span >= min_span


@dataclass(frozen=True)
class PostCheck:
    """What the column over a stem looks like (see ``OverheadIndex.bare_post``)."""

    #: height of the first break in the column (m)
    top: float
    #: share of the shaft's 20 cm slices with branches or leaves within 0.7 m of it: at least a
    #: fifth as many points as the shaft itself
    attached: float
    #: points per metre just below the top, relative to the shaft: 1 = ends abruptly; a trunk
    #: fades out in its crown (0.02-0.16 for simulated pines, 1.1-2.4 for lamp posts)
    end_density: float
    #: points around it more than 0.5 m above its top: the scanner did see that high
    seen_above: int
    #: how many of 8 directions around the shaft have leaves or branches 1-2.5 m below its top: a
    #: tree's own crown wraps it, a neighbour's reaches a lamp from one side
    crown_sides: int = 0

    def is_post(self) -> bool:
        """A bare shaft that ends abruptly, where the scanner could have seen more."""
        return (
            2.8 <= self.top <= 15.0
            and self.attached <= 0.55
            and self.end_density >= 0.5
            and self.seen_above >= 100
            and self.crown_sides < 6
        )


#: ``OverheadIndex.shaft``: the stretch looked at, from and to this far above breast height (m)
SHAFT_FROM, SHAFT_TO = 0.3, 1.7
#: ``OverheadIndex.goes_through``: the same above a flat layer
THROUGH_FROM, THROUGH_TO = 0.3, 1.3


@dataclass(frozen=True)
class ShaftCheck:
    """
    How the circle fitted at breast height goes on above it, in the whole scan rather than in
    the points the clustering gave the tree (see ``OverheadIndex.shaft``).

    On nine simulated scans with known trunks, trees had ``unbroken`` 0.71-1 and ``clean`` 0.70-1
    (1st percentile 0.84). Bins, stumps and shrubs had ``unbroken`` under 0.45.
    """

    unbroken: float  # share of 20 cm slices with at least 4 points on the surface
    clean: float  # surface points, as a share of those and the points up to 14 cm from it
    inside: float  # points well inside the circle per surface point: a trunk is hollow

    def is_trunk(self) -> bool:
        return self.unbroken >= 0.8 and self.clean >= 0.75 and self.inside <= 0.1


class OverheadIndex:
    """Height-normalized points between ``z_min`` and ``z_max``, thinned, indexed in XY."""

    def __init__(
        self,
        normalized: np.ndarray,
        raw_z: np.ndarray | None = None,
        z_min: float = 1.5,
        z_max: float = 40.0,
    ):
        """
        :param normalized: (N, 3) points with z = height above the terrain model.
        :param raw_z: the same points' elevations. Planes are fitted to these: the terrain
            model's few-cm bumps, subtracted point by point, roughen a smooth roof enough to
            fail the 3 cm plane test (a real post scored 0.17 instead of 0.42). Without it,
            heights are used (fine for flat ground).
        """
        p = np.asarray(normalized, dtype=float)
        rz = p[:, 2] if raw_z is None else np.asarray(raw_z, dtype=float)
        keep = (p[:, 2] >= z_min) & (p[:, 2] <= z_max)
        p, rz = p[keep], rz[keep]
        if len(p):
            k = np.floor(p / VOXEL).astype(np.int64)
            k -= k.min(axis=0)
            span = k.max(axis=0) + 1
            key = (k[:, 0] * span[1] + k[:, 1]) * span[2] + k[:, 2]
            _, first = np.unique(key, return_index=True)
            p, rz = p[first], rz[first]
        self.points = p  # x, y, height above terrain
        self.raw = np.column_stack([p[:, :2], rz]) if len(p) else p  # x, y, elevation
        self.tree = cKDTree(p[:, :2]) if len(p) else None

    def roof(
        self, x: float, y: float, radius: float, base: float, seed: int = 0
    ) -> RoofCheck | None:
        """
        The smoothest near-horizontal plane over the stem at (x, y) with stem ``radius``,
        using points above ``base`` (m above ground) and more than radius + 10 cm from the
        axis. None when too little is overhead to tell.
        """
        if self.tree is None:
            return None
        # sorted: the result must not depend on the k-d tree's internal order (it did, and
        # borderline posts flipped when the index changed)
        idx = np.sort(np.asarray(self.tree.query_ball_point([x, y], RADIUS), dtype=np.int64))
        h = self.points[idx]
        d = np.hypot(h[:, 0] - x, h[:, 1] - y)
        sel = (h[:, 2] > base) & (h[:, 2] < ROOF_TOP) & (d > radius + 0.10)
        q = self.raw[idx][sel]  # planes in elevation
        height_offset = float(np.median(h[sel, 2] - q[:, 2])) if sel.any() else 0.0
        if len(q) < 100:
            return None
        rng = np.random.default_rng(seed)
        best, best_n, best_count = None, None, -1
        for _ in range(ROOF_TRIES):
            s = q[rng.choice(len(q), 3, replace=False)]
            n = np.cross(s[1] - s[0], s[2] - s[0])
            norm = np.linalg.norm(n)
            if norm < 1e-9:
                continue
            n = n / norm
            if abs(n[2]) < 0.8:  # roofs are within ~37 deg of horizontal
                continue
            dist = (q - s[0]) @ n
            inl = np.abs(dist) < 0.03
            if inl.sum() > best_count:
                best_count, best, best_n = int(inl.sum()), (s[0], dist), n
        if best is None:
            return None
        dist = best[1] * np.sign(best_n[2])  # positive = above the plane
        inl = np.abs(dist) < 0.03
        cells = np.unique(np.floor(q[inl, :2] / 0.2).astype(np.int64), axis=0)
        disc = np.pi * RADIUS**2 / 0.04
        return RoofCheck(
            plane_fraction=float(inl.mean()),
            span=float(len(cells) / disc),
            above_fraction=float(np.mean(dist > 0.5)),
            plane_height=float(np.median(q[inl, 2]) + height_offset),
            layer_fraction=float(inl.sum() / max(1, np.sum(np.abs(dist) < 0.5))),
        )

    def visible_height(self, x: float, y: float, radius: float) -> float:
        """
        Height (m above ground) of the top of what is seen directly above a stem: the 99th
        percentile within max(1 m, 2 x radius) of its axis. A vehicle lidar often cannot see
        crown tops, so this is a lower bound on tree height, not the height. NaN if nothing.
        """
        if self.tree is None:
            return float("nan")
        idx = self.tree.query_ball_point([x, y], max(1.0, 2.0 * radius))
        if len(idx) < 20:
            return float("nan")
        return float(np.percentile(self.points[idx, 2], 99))

    def column_profile(self, x: float, y: float, radius: float) -> tuple[float, float]:
        """
        (top, crown_share) of what is above 2.5 m within 3 m of a stem: the column's top
        (99th percentile of points within radius + 0.3 m of the axis) and the share of the
        material that lies away from the column (more than radius + 0.5 m out). A tree shows
        a crown (0.7-0.9 on the 2022-03-08 drive); a pole, a dead snag, or a tall trunk whose
        crown is above the scanner's view, a bare column (0.05). NaN when nothing is seen.
        """
        nan = float("nan")
        if self.tree is None:
            return nan, nan
        idx = self.tree.query_ball_point([x, y], 3.0)
        q = self.points[idx]
        q = q[q[:, 2] > 2.5]
        if len(q) < 20:
            return nan, nan
        d = np.hypot(q[:, 0] - x, q[:, 1] - y)
        r = max(radius, 0.05)
        col, crown = d < r + 0.3, d >= r + 0.5
        top = float(np.percentile(q[col, 2], 99)) if col.sum() >= 20 else nan
        return top, float(crown.sum() / max(1, crown.sum() + col.sum()))

    def shaft(
        self, x: float, y: float, axis: tuple[float, float, float], radius: float, height: float,
        low: float = SHAFT_FROM, high: float = SHAFT_TO, search: bool = False,
    ) -> ShaftCheck | None:
        """
        Follow a stem fitted at ``height`` (breast height) up along its ``axis``, from ``low`` to
        ``high`` above it. None when nothing is seen there.

        :param search: look up to 15 cm beside the axis and for a trunk up to 8 cm thinner: far
            above breast height the fitted lean and the taper no longer tell where it is.
        """
        if self.tree is None or axis[2] <= 0:
            return None
        lean = np.array([axis[0], axis[1]]) / axis[2]
        reach = radius + 0.4 + float(np.hypot(*lean)) * high
        q = self.points[np.asarray(self.tree.query_ball_point([x, y], reach), dtype=np.int64)]
        up = q[:, 2] - height
        zone = (up >= low) & (up < high)
        q, up = q[zone], up[zone]
        dx, dy = q[:, 0] - x - lean[0] * up, q[:, 1] - y - lean[1] * up
        off = np.hypot(dx, dy) - radius
        if search:
            steps = np.arange(-5, 6) * 0.03
            tries = (
                np.hypot(dx - sx, dy - sy) - max(radius - thinner, 0.03)
                for thinner in (0.0, 0.02, 0.04) for sx in steps for sy in steps
            )
            off = max(tries, key=lambda e: int(np.sum(np.abs(e) < 0.04)))
        on = np.abs(off) < 0.04
        if not on.any():
            return None
        n_slices = int(round((high - low) / 0.2))
        counts = np.histogram(up[on], bins=np.linspace(low, high, n_slices + 1))[0]
        beside = np.sum((off >= 0.04) & (off < 0.14))
        return ShaftCheck(
            unbroken=float(np.mean(counts >= 4)),
            clean=float(on.sum() / (on.sum() + beside)),
            inside=float(np.sum(off < -max(0.04, 0.4 * radius)) / on.sum()),
        )

    def goes_through(
        self, x: float, y: float, axis: tuple[float, float, float], radius: float, height: float,
        layer: float,
    ) -> bool:
        """
        Whether a stem goes on above a flat ``layer`` (m above ground): a post ends at its roof,
        a trunk does not. The lower branches of a dense tree can lie flat enough for a roof.
        """
        low = layer - height + THROUGH_FROM
        shaft = self.shaft(
            x, y, axis, radius, height, low, low + THROUGH_TO - THROUGH_FROM, search=True
        )
        return shaft is not None and shaft.is_trunk()

    def bare_post(self, x: float, y: float, radius: float) -> PostCheck | None:
        """
        How the column over a stem goes up and ends. Unlike :meth:`column_profile`, only what
        touches the shaft counts, so a lamp post between street trees is not given their
        crowns. None when too little of the column is seen.
        """
        if self.tree is None:
            return None
        q = self.points[np.sort(np.asarray(self.tree.query_ball_point([x, y], 4.0), dtype=np.int64))]
        d, z = np.hypot(q[:, 0] - x, q[:, 1] - y), q[:, 2]
        r = max(radius, 0.05)
        core = z[(d < r + 0.15) & (z > 1.5)]
        if len(core) < 20:
            return None
        zs = np.sort(core)
        gaps = np.flatnonzero(np.diff(zs) > 0.5)
        top = float(zs[gaps[0]] if len(gaps) else zs[-1])
        near = (d >= r + 0.15) & (d < r + 0.7)
        shell = z[near]
        # the last metre is left out: lamps and signs sit there
        n_slices = max(0, int(np.ceil((top - 1.0 - 1.8) / 0.2 - 1e-9)))
        lows = 1.8 + 0.2 * np.arange(n_slices)
        # a few stray points are not branches: a lamp in the outer leaves of a crown has 2-3 per
        # slice next to a shaft of ~23
        beside = [float(np.sum((shell >= h) & (shell < h + 0.2))) for h in lows]
        shaft = [float(np.sum((core >= h) & (core < h + 0.2))) for h in lows]
        enough = max(1.0, 0.2 * float(np.median(shaft))) if n_slices else 1.0
        attached = float(np.mean([n >= enough for n in beside])) if n_slices else 1.0

        def density(lo: float, hi: float) -> float:
            return float(np.sum((core > lo) & (core <= hi)) / (hi - lo))

        end = density(top - 0.8, top - 0.1) / max(1.0, density(1.6, max(2.0, top - 0.8)))
        seen = int(np.sum((d >= 1.0) & (z > top + 0.5)))
        wrap = near & (z >= top - 2.5) & (z < top - 1.0)
        side = np.floor(np.arctan2(q[wrap, 1] - y, q[wrap, 0] - x) / (np.pi / 4)).astype(int) % 8
        sides = int(np.sum(np.bincount(side, minlength=8) >= 3))
        return PostCheck(top, attached, end, seen, sides)

    def wall(self, x: float, y: float, radius: float) -> tuple[float, float]:
        """
        (share, length) of the best vertical plane through a stem's surface: the share of the
        material within 1.5 m and 1.5-3.5 m high that lies within 3 cm of it, and its length
        (m). A corner or a strip of a house wall fits a big circle seen from one side.
        """
        if self.tree is None:
            return 0.0, 0.0
        q = self.points[np.sort(np.asarray(self.tree.query_ball_point([x, y], 1.5), dtype=np.int64))]
        q = q[q[:, 2] < 3.5]
        if len(q) < 60:
            return 0.0, 0.0
        dx, dy = q[:, 0] - x, q[:, 1] - y
        reach = radius + 0.08
        offsets = np.arange(-int(reach / 0.02), int(reach / 0.02) + 1) * 0.02
        best, cells = 0, 0
        for k in range(90):  # every 2 degrees: the same result on every run
            a = np.pi * k / 90
            e = np.sort(dx * np.cos(a) + dy * np.sin(a))
            n = np.searchsorted(e, offsets + 0.03) - np.searchsorted(e, offsets - 0.03)
            i = int(np.argmax(n))
            if n[i] > best:
                on = np.abs(dx * np.cos(a) + dy * np.sin(a) - offsets[i]) < 0.03
                along = dy[on] * np.cos(a) - dx[on] * np.sin(a)
                best, cells = int(n[i]), len(np.unique(np.floor(along / 0.1)))
        return best / len(q), cells * 0.1
