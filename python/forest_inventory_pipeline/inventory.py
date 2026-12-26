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
End-to-end tree inventory: load -> ground segmentation -> height normalization ->
instance segmentation -> breast-height stem fit with DBH confidence intervals ->
metric plugins -> exporters.

Each stage is a plain function on numpy arrays so the web app can cache stages
independently (slow stages re-run only when their own parameters change).
"""

from __future__ import annotations

import os
import time
from dataclasses import asdict, dataclass, replace
from pathlib import Path
from typing import Callable, Mapping, Sequence

import numpy as np
from scipy.spatial import KDTree

from . import canopy, exclusions, rain
from .errors import FitError, InputDataError, ParameterError, StageError
from .structures import OverheadIndex
from .guards import (  # noqa: F401  (part of this module's interface)
    BYTES_PER_POINT,
    _file_extent,
    _las_crs,
    available_memory_bytes,
    check_knn_memory,
    check_memory,
    peak_memory_bytes,
    preflight_las_memory,
    separate_frames,
)
from .rejections import REJECTION_REASONS, rejection_summary  # noqa: F401
from .plugins import ExportContext, load_plugins, registry
from .preprocess.height_normalization import interpolate_ground_z
from .records import (
    STATUS_ADDED,
    STATUS_CANOPY,
    STATUS_EXCLUDED,
    STATUS_FAILED,
    STATUS_OK,
    STATUS_WARNING,
    TreeRecord,
)
from .traits.dbh.robust_fit import FitParams, band_points, fit_stem, refit_params
from .units import METRES_PER_UNIT as METRES_PER_UNIT_
from .utils import logger

ProgressFn = Callable[[float, str], None]


def _require(cond: bool, msg: str) -> None:
    if not cond:
        raise ParameterError(msg)


@dataclass
class GroundParams:
    """Cloth Simulation Filter + IDW normalization parameters."""

    cloth_resolution: float = 0.5
    class_threshold: float = 0.5
    rigidness: int = 3
    time_step: float = 0.65
    iterations: int = 500
    slope_smooth: bool = False
    idw_k: int = 5
    idw_p: float = 2.0
    idw_rmax: float = 10.0
    #: drop CSF "ground" points this far above the local terrain (None disables)
    refine_tolerance: float | None = 0.15
    refine_cell: float = 1.0
    #: where ground comes from: "auto" (the file's ASPRS ground class if present, else CSF),
    #: "csf" (always run the Cloth Simulation Filter), "classification" (require class 2)
    source: str = "auto"

    def __post_init__(self):
        _require(
            self.source in ("auto", "csf", "classification"),
            f"source must be auto, csf or classification, got {self.source!r}",
        )
        _require(
            self.refine_tolerance is None or 0.01 <= self.refine_tolerance <= 2,
            f"refine_tolerance must be None or in [0.01, 2] m, got {self.refine_tolerance}",
        )
        _require(
            0.1 <= self.refine_cell <= 20,
            f"refine_cell must be in [0.1, 20] m, got {self.refine_cell}",
        )
        _require(
            0.05 <= self.cloth_resolution <= 10,
            f"cloth_resolution must be in [0.05, 10] m, got {self.cloth_resolution}",
        )
        _require(
            0.01 <= self.class_threshold <= 5,
            f"class_threshold must be in [0.01, 5] m, got {self.class_threshold}",
        )
        _require(self.rigidness in (1, 2, 3), f"rigidness must be 1, 2 or 3, got {self.rigidness}")
        _require(
            0.01 <= self.time_step <= 2, f"time_step must be in [0.01, 2], got {self.time_step}"
        )
        _require(
            10 <= self.iterations <= 5000,
            f"iterations must be in [10, 5000], got {self.iterations}",
        )
        _require(1 <= self.idw_k <= 64, f"idw_k must be in [1, 64], got {self.idw_k}")
        _require(0 < self.idw_p <= 10, f"idw_p must be in (0, 10], got {self.idw_p}")
        _require(self.idw_rmax > 0, f"idw_rmax must be > 0, got {self.idw_rmax}")


@dataclass
class SegmentParams:
    """Quickshift++ instance segmentation on a height slice of the normalized cloud."""

    k: int = 150
    beta: float = 0.5
    voxel_size: float | None = 0.15
    min_z: float = 1.0
    max_z: float | None = 4.0
    upsample: bool = True
    min_tree_points: int = 50
    #: stop before the k-NN query when its neighbour arrays would not fit in free memory;
    #: ``fip inventory --no-memory-check`` turns this off together with the other memory guards
    memory_check: bool = True
    #: search cluster cores on the lower trunk (1.0-2.2 m) only, instead of in the whole slice
    lower_trunk_cores: bool = False

    def __post_init__(self):
        _require(
            isinstance(self.lower_trunk_cores, bool),
            f"lower_trunk_cores must be true or false, got {self.lower_trunk_cores!r}",
        )
        _require(2 <= self.k <= 2000, f"k must be in [2, 2000], got {self.k}")
        _require(0 < self.beta < 1, f"beta must be in (0, 1), got {self.beta}")
        _require(
            self.voxel_size is None or 0.005 <= self.voxel_size <= 2,
            f"voxel_size must be None or in [0.005, 2] m, got {self.voxel_size}",
        )
        _require(self.min_z >= 0, f"min_z must be >= 0, got {self.min_z}")
        _require(
            self.max_z is None or self.max_z > self.min_z,
            f"max_z must be > min_z, got {self.max_z} <= {self.min_z}",
        )
        _require(
            self.min_tree_points >= 3, f"min_tree_points must be >= 3, got {self.min_tree_points}"
        )


def _non_default(params) -> dict:
    """Fields of a params dataclass that differ from its defaults."""
    base = asdict(type(params)())
    return {k: v for k, v in asdict(params).items() if base.get(k) != v}


def log_run_settings(gp: GroundParams, sp: SegmentParams, fp: FitParams | None = None) -> None:
    """Log the segmentation settings once at the start of a run, plus any ground or fit
    setting that differs from the defaults, so a log shows exactly what produced a result."""
    top = "none" if sp.max_z is None else f"{sp.max_z:g}"
    logger.info(
        f"segmentation settings: height slice {sp.min_z:g}-{top} m, k={sp.k}, beta={sp.beta:g}, "
        f"voxel={sp.voxel_size}, min_tree_points={sp.min_tree_points}, upsample={sp.upsample}, "
        f"lower_trunk_cores={sp.lower_trunk_cores}"
    )
    for label, params in (("ground", gp), ("fit", fp)):
        if params is not None:
            changed = _non_default(params)
            if changed:
                logger.info(
                    f"{label} settings changed from defaults: "
                    + ", ".join(f"{k}={v}" for k, v in changed.items())
                )


def check_band_inside_slice(fit: FitParams, seg: SegmentParams) -> list[str]:
    """The DBH band must lie within the clustered height slice, or trees lose band points."""
    issues = []
    lo, hi = fit.breast_height - fit.band_half_width, fit.breast_height + fit.band_half_width
    if lo < seg.min_z:
        issues.append(
            f"DBH band starts at {lo:.2f} m but the cluster slice starts at min_z={seg.min_z} m"
        )
    if seg.max_z is not None and hi > seg.max_z:
        issues.append(
            f"DBH band ends at {hi:.2f} m but the cluster slice ends at max_z={seg.max_z} m"
        )
    return issues


def check_fit_settings(fit: FitParams, seg: SegmentParams) -> list[str]:
    """Combinations of settings that are allowed but probably not intended, as warnings."""
    lean = rain.lean_warning(fit)
    return check_band_inside_slice(fit, seg) + ([lean] if lean else [])


# --------------------------------------------------------------------------- stages


NOISE_CLASSES = (7, 18)  # ASPRS low / high noise


@dataclass
class LoadedCloud:
    """A point cloud in metres plus what was learned about it while reading."""

    xyz: np.ndarray
    classification: np.ndarray | None
    units: str  # the unit the file(s) were in (used as the default output unit)
    crs: str | None
    crs_wkt: str | None
    sources: list[str]


def expand_inputs(paths: str | Path | Sequence[str | Path]) -> list[Path]:
    """Files as given; a folder (that is not a ROS2 bag) expands to the supported files in it."""
    load_plugins()
    items = [paths] if isinstance(paths, (str, Path)) else list(paths)
    if not items:
        raise InputDataError("no input given")
    out: list[Path] = []
    for item in items:
        p = Path(item).expanduser()
        if not p.exists():
            raise InputDataError(f"input not found: {p}")
        if p.is_dir() and not (p / "metadata.yaml").exists():
            supported = {e for r in registry.readers.values() for e in r.extensions if e != "/"}
            found = sorted(f for f in p.iterdir() if f.is_file() and f.suffix.lower() in supported)
            # .txt/.csv/.asc are generic: a folder usually also holds results tables
            # (trees.csv) or notes, which must not be read as points. Use them only
            # when the folder has no real point cloud files.
            generic = {".txt", ".csv", ".asc"}
            cloud_files = [f for f in found if f.suffix.lower() not in generic]
            if cloud_files and len(cloud_files) < len(found):
                skipped = [f.name for f in found if f.suffix.lower() in generic]
                logger.info(
                    f"{p}: ignoring text/CSV files in a folder with point clouds: {skipped}"
                )
                found = cloud_files
            if not found:
                raise InputDataError(
                    f"{p}: folder has no supported point cloud files ({sorted(supported)})"
                )
            logger.info(f"{p}: {len(found)} files")
            out += found
        else:
            out.append(p)
    return out


def load_cloud(
    paths: str | Path | Sequence[str | Path],
    reader: str | None = None,
    units: str = "auto",
    crop: str | Sequence[float] | None = None,
    keep_noise: bool = False,
    check_frames: bool = True,
    **reader_options,
) -> LoadedCloud:
    """
    Read one or more point clouds (e.g. LAS tiles) and return them merged, in metres.

    :param check_frames: refuse several files that look like separate SLAM/odometry runs,
        each in its own local frame (see :func:`separate_frames`); False when they really
        share one frame.

    :param units: unit of the files' coordinates: ``auto`` (from the file header, metres if
        none is declared), ``m``, ``ft`` or ``us_ft``. An explicit unit overrides the header.
    :param crop: ``xmin,ymin,xmax,ymax`` in the files' own units; LAS files are cropped
        while reading, so only the kept points are held in memory.
    :param keep_noise: keep points classified as noise (ASPRS 7, 18); dropped by default.
    """
    from .plugins import PointCloudData
    from .plugins.builtin.readers import parse_bbox
    from .units import guess_unit_hint, normalize_unit

    requested = "auto" if units in (None, "", "auto") else normalize_unit(units)
    bbox = parse_bbox(crop)
    files = expand_inputs(paths)
    parts: list[tuple[Path, PointCloudData]] = []
    extents: list[tuple] = []
    las_only = all(p.suffix.lower() in (".las", ".laz") for p in files)
    if check_frames and len(files) > 1 and las_only:
        # from the headers, before reading gigabytes of points
        separate_frames([(p, _file_extent(p, None), _las_crs(p)) for p in files])
        check_frames = False
    t0 = time.perf_counter()
    for path in files:
        rdr = registry.reader_for(path, reader)
        opts = dict(reader_options)
        if bbox is not None and any(o.name == "crop" for o in rdr.options):
            opts["crop"] = ",".join(str(v) for v in bbox)
        logger.info(f"reading {path} with reader '{rdr.name}'")
        try:
            data = rdr.read(path, **opts)
        except InputDataError:
            raise
        except Exception as exc:
            raise InputDataError(
                f"reader '{rdr.name}' failed on {path.name}: {type(exc).__name__}: {exc}"
            ) from exc
        if not isinstance(data, PointCloudData):
            data = PointCloudData(xyz=np.asarray(data, dtype=np.float64))
        extents.append((path, _file_extent(path, data), data.crs))
        if bbox is not None and not data.cropped:
            m = (
                (data.xyz[:, 0] >= bbox[0])
                & (data.xyz[:, 0] <= bbox[2])
                & (data.xyz[:, 1] >= bbox[1])
                & (data.xyz[:, 1] <= bbox[3])
            )
            data.xyz = data.xyz[m]
            if data.classification is not None:
                data.classification = data.classification[m]
        if len(data.xyz) == 0:
            logger.warning(f"{path.name}: no points (after crop); skipped")
            continue
        parts.append((path, data))
    if check_frames:
        separate_frames(extents)
    if not parts:
        raise InputDataError("no points to process" + (f" inside crop box {bbox}" if bbox else ""))

    # units: explicit beats header; tiles must agree
    declared = {d.units for _, d in parts if d.units}
    silent = [pth.name for pth, d in parts if not d.units]
    if declared and silent and requested == "auto":
        # applying one file's units to a file that declares none would silently corrupt it
        raise InputDataError(
            f"{len(parts) - len(silent)} file(s) declare units ({', '.join(sorted(declared))}) but "
            f"{', '.join(silent[:3])}{'...' if len(silent) > 3 else ''} declare none; "
            "set the units explicitly (--units m|ft|us_ft) if they are all in the same unit"
        )
    if len(declared) > 1:
        raise InputDataError(
            f"input files declare different units {sorted(declared)}; process them separately"
        )
    header_unit = declared.pop() if declared else None
    if requested == "auto":
        unit = header_unit or "m"
        logger.info(
            f"units: {unit} ({'from the file header' if header_unit else 'none declared, assuming metres'})"
        )
    else:
        unit = requested
        if header_unit and header_unit != unit:
            logger.warning(
                f"units set to {unit}, but the file header says {header_unit}; using {unit}"
            )
    z_declared = {d.z_units for _, d in parts if d.z_units}
    z_unit = unit if (requested != "auto" or not z_declared) else z_declared.pop()
    if z_unit != unit:
        logger.warning(
            f"horizontal units {unit} but vertical units {z_unit} (from header); converting each"
        )

    crss = {d.crs for _, d in parts if d.crs}
    if len(crss) > 1:
        raise InputDataError(f"input files use different coordinate systems {sorted(crss)}")
    crs = crss.pop() if crss else None
    wkt = next((d.crs_wkt for _, d in parts if d.crs_wkt), None)

    xyz = np.concatenate([d.xyz for _, d in parts])
    have_cls = all(d.classification is not None for _, d in parts)
    cls = np.concatenate([d.classification for _, d in parts]) if have_cls else None
    if len(parts) > 1 and not have_cls and any(d.classification is not None for _, d in parts):
        logger.warning("only some files are classified; ignoring the classification")

    if cls is not None and not keep_noise:
        noise = np.isin(cls, NOISE_CLASSES)
        if noise.any():
            logger.info(f"dropped {int(noise.sum()):,} points classified as noise (ASPRS 7/18)")
            xyz, cls = xyz[~noise], cls[~noise]

    if unit != "m" or z_unit != "m":
        f_xy, f_z = METRES_PER_UNIT_[unit], METRES_PER_UNIT_[z_unit]
        xyz = xyz * np.array([f_xy, f_xy, f_z])
        logger.info(f"converted coordinates from {unit} to metres")
    else:
        hint = guess_unit_hint(xyz)
        if hint:
            logger.warning(f"{hint}")
    name = files[0].name if len(files) == 1 else f"{len(files)} files"
    _validate_points(xyz, name)
    extent = xyz.max(axis=0) - xyz.min(axis=0)
    logger.info(
        f"loaded {len(xyz):,} points from {name} in {time.perf_counter() - t0:.1f}s; extent "
        f"{extent[0]:.1f} x {extent[1]:.1f} x {extent[2]:.1f} m"
        + (f"; CRS {crs}" if crs else "")
        + ("; has ground classification" if cls is not None and np.any(cls == 2) else "")
    )
    return LoadedCloud(
        xyz=xyz,
        classification=cls,
        units=unit,
        crs=crs,
        crs_wkt=wkt,
        sources=[str(f) for f, _ in parts],
    )


def load_points(
    path: str | Path, reader: str | None = None, units: str = "m", **reader_options
) -> np.ndarray:
    """Read a point cloud and return xyz in metres (see :func:`load_cloud` for options)."""
    return load_cloud(path, reader=reader, units=units, **reader_options).xyz


def _validate_points(xyz: np.ndarray, name: str) -> None:
    if not isinstance(xyz, np.ndarray) or xyz.ndim != 2 or xyz.shape[1] != 3:
        raise InputDataError(
            f"{name}: reader must return an (N, 3) array, got {getattr(xyz, 'shape', type(xyz))}"
        )
    if len(xyz) < 100:
        raise InputDataError(f"{name}: only {len(xyz)} points; a forest plot needs far more")
    if not np.all(np.isfinite(xyz)):
        raise InputDataError(f"{name}: contains NaN/inf coordinates")
    extent = xyz.max(axis=0) - xyz.min(axis=0)
    if extent[2] < 1.5:
        raise InputDataError(
            f"{name}: vertical extent is only {extent[2]:.2f} m; DBH needs stems up to at least 1.5 m"
        )
    if np.max(extent) > 5000:
        logger.warning(
            f"{name}: extent {np.max(extent):.0f} units - is the cloud in metres? Parameters assume "
            "metres; for feet use units=ft (CLI: --units ft)."
        )


GROUND_CLASSES = (2, 8)  # ASPRS ground, model key-point (a ground subset in LAS 1.0-1.3)


def segment_ground(
    points: np.ndarray, params: GroundParams, classification: np.ndarray | None = None
) -> tuple[np.ndarray, np.ndarray]:
    """
    Return (ground_xyz, non_ground_xyz).

    Uses the file's ASPRS ground classification when ``params.source`` allows it and the
    cloud has one (at least 100 ground points), otherwise the Cloth Simulation Filter.
    The stem-base refinement runs in both cases.
    """
    use_cls = False
    if params.source != "csf" and classification is not None:
        is_ground = np.isin(classification, GROUND_CLASSES)
        n_ground = int(is_ground.sum())
        if n_ground >= 100 and n_ground < len(points):
            use_cls = True
        elif params.source == "classification":
            raise StageError(
                "ground",
                f"the file has only {n_ground} ground-classified points; use ground source csf",
            )
    elif params.source == "classification":
        raise StageError(
            "ground", "ground source is 'classification' but the input has no classification"
        )
    if use_cls:
        t0 = time.perf_counter()
        ground_xyz, non_ground_xyz = points[is_ground], points[~is_ground]
        logger.info(
            f"ground from the file's classification (ASPRS 2/8): {len(ground_xyz):,} points"
        )
        return _finish_ground(ground_xyz, non_ground_xyz, params, t0)
    return _segment_ground_csf(points, params)


def _finish_ground(ground_xyz, non_ground_xyz, params: GroundParams, t0: float):
    if params.refine_tolerance is not None:
        ground_xyz, lifted = refine_ground(ground_xyz, params.refine_cell, params.refine_tolerance)
        if len(lifted):
            non_ground_xyz = np.concatenate([non_ground_xyz, lifted])
            logger.info(
                f"ground refinement moved {len(lifted):,} points (stem bases, low vegetation) "
                f"more than {params.refine_tolerance} m above the terrain to non-ground"
            )
    if len(non_ground_xyz) == 0:
        raise StageError(
            "ground", "every point was classified as ground; try a smaller class_threshold"
        )
    logger.info(
        f"ground segmentation: {len(ground_xyz):,} ground / {len(non_ground_xyz):,} non-ground "
        f"in {time.perf_counter() - t0:.1f}s"
    )
    return ground_xyz, non_ground_xyz


def _segment_ground_csf(points: np.ndarray, params: GroundParams) -> tuple[np.ndarray, np.ndarray]:
    try:
        import CSF
    except ImportError as exc:
        raise StageError("ground", "cloth-simulation-filter is not installed") from exc
    t0 = time.perf_counter()
    csf = CSF.CSF()
    csf.params.bSloopSmooth = params.slope_smooth
    csf.params.cloth_resolution = params.cloth_resolution
    csf.params.rigidness = params.rigidness
    csf.params.time_step = params.time_step
    csf.params.class_threshold = params.class_threshold
    csf.params.interations = params.iterations  # sic: CSF's attribute name
    csf.setPointCloud(np.ascontiguousarray(points, dtype=np.float64))
    ground, non_ground = CSF.VecInt(), CSF.VecInt()
    csf.do_filtering(ground, non_ground, exportCloth=False)
    g, ng = np.asarray(ground, dtype=np.int64), np.asarray(non_ground, dtype=np.int64)
    if len(g) < 10:
        raise StageError(
            "ground",
            f"only {len(g)} ground points found; try a larger cloth_resolution or class_threshold",
        )
    return _finish_ground(points[g], points[ng], params, t0)


def refine_ground(
    ground: np.ndarray, cell: float, tolerance: float
) -> tuple[np.ndarray, np.ndarray]:
    """
    Remove points CSF labelled as ground that sit clearly above the terrain.

    CSF's ``class_threshold`` keeps everything within that distance of the cloth, which
    includes the lowest part of every stem. Those points lift the interpolated terrain
    under trees, shifting the breast-height band upward (DBH bias on tapered stems) and
    the reported ground elevation. Here each ``cell`` x ``cell`` column gets a terrain level
    from the 10th percentile of its points (true ground dominates the low end even under a
    stem), and points more than ``tolerance`` above it are returned as non-ground. Using
    each cell's own level (no neighbourhood minimum) keeps it unbiased on slopes.

    :return: (kept_ground, lifted_points)
    """
    ij = np.floor((ground[:, :2] - ground[:, :2].min(axis=0)) / cell).astype(np.int64)
    _, cell_id = np.unique(ij, axis=0, return_inverse=True)
    cell_id = cell_id.ravel()
    order = np.argsort(cell_id, kind="stable")
    sorted_ids = cell_id[order]
    _, starts = np.unique(sorted_ids, return_index=True)
    ends = np.r_[starts[1:], len(order)]
    level = np.empty(len(starts))
    z_sorted = ground[order, 2]
    for c, (s, e) in enumerate(zip(starts, ends)):
        level[c] = np.percentile(z_sorted[s:e], 10)
    keep = ground[:, 2] <= level[cell_id] + tolerance
    return ground[keep], ground[~keep]


def normalize_heights(
    ground: np.ndarray, non_ground: np.ndarray, params: GroundParams
) -> np.ndarray:
    """Non-ground points with z replaced by height above the interpolated terrain."""
    t0 = time.perf_counter()
    gz = interpolate_ground_z(
        ground, non_ground, k=params.idw_k, p=params.idw_p, rmax=params.idw_rmax
    )
    out = non_ground.copy()
    out[:, 2] -= gz
    below = int(np.sum(out[:, 2] < -0.5))
    if below > 0.01 * len(out):
        logger.warning(
            f"{below:,} points lie > 0.5 m below the terrain model; ground segmentation may be off"
        )
    logger.info(f"height normalization done in {time.perf_counter() - t0:.1f}s")
    return out


def _voxel_downsample(points: np.ndarray, voxel: float) -> np.ndarray:
    keys = np.floor(points / voxel).astype(np.int64)
    _, inverse = np.unique(keys, axis=0, return_inverse=True)
    inverse = inverse.ravel()
    counts = np.bincount(inverse)
    out = np.zeros((len(counts), 3))
    for d in range(3):
        out[:, d] = np.bincount(inverse, weights=points[:, d]) / counts
    return out


def segment_trees(normalized: np.ndarray, params: SegmentParams) -> tuple[np.ndarray, np.ndarray]:
    """
    Quickshift++ instance segmentation on the height slice [min_z, max_z].

    :return: (slice_points, labels); labels are -1 for noise / unassigned.
    """
    try:
        from .cluster import project_2d_then_cluster_3d
    except ImportError as exc:
        raise StageError(
            "segment",
            f"the quickshift++ extension is not built ({exc}). Reinstall with: pip install -e .",
        ) from exc
    from .cloud import Cloud

    t0 = time.perf_counter()
    z = normalized[:, 2]
    mask = z > params.min_z
    if params.max_z is not None:
        mask &= z < params.max_z
    sliced = normalized[mask]
    if len(sliced) < params.k + 1:
        raise StageError(
            "segment",
            f"only {len(sliced)} points between {params.min_z} and {params.max_z} m (need > k={params.k})",
        )
    work = _voxel_downsample(sliced, params.voxel_size) if params.voxel_size else sliced
    if len(work) < params.k + 1:
        raise StageError(
            "segment",
            f"{len(work)} points after voxel_size={params.voxel_size} downsampling (need > k={params.k}); reduce voxel_size or k",
        )
    if params.memory_check:
        check_knn_memory(len(work), params.k)
    logger.info(
        f"clustering {len(work):,} points (slice {len(sliced):,}) with k={params.k}, beta={params.beta}"
    )
    try:
        clustered = project_2d_then_cluster_3d(
            Cloud.from_points(work),
            k=params.k,
            beta=params.beta,
            lower_trunk_cores=params.lower_trunk_cores,
        )
    except Exception as exc:
        raise StageError("segment", f"quickshift++ failed: {type(exc).__name__}: {exc}") from exc
    labels_low = clustered.instance.ravel().astype(np.int64)

    if params.voxel_size and params.upsample:
        tree = KDTree(work)
        dist, idx = tree.query(sliced, k=1, distance_upper_bound=2 * params.voxel_size, workers=-1)
        labels = np.full(len(sliced), -1, dtype=np.int64)
        ok = np.isfinite(dist)
        labels[ok] = labels_low[idx[ok]]
        points_out = sliced
    else:
        labels, points_out = labels_low, work
    n_inst = len(np.unique(labels[labels >= 0]))
    logger.info(f"segmentation: {n_inst} instances in {time.perf_counter() - t0:.1f}s")
    return points_out, labels


def group_trees(points: np.ndarray, labels: np.ndarray, min_points: int) -> dict[int, np.ndarray]:
    if len(points) != len(labels):
        raise StageError("group", f"{len(points)} points but {len(labels)} labels")
    order = np.argsort(labels, kind="stable")
    sorted_labels = labels[order]
    uniq, starts = np.unique(sorted_labels, return_index=True)
    ends = np.r_[starts[1:], len(sorted_labels)]
    trees, small = {}, 0
    for lab, s, e in zip(uniq, starts, ends):
        if lab < 0:
            continue
        if e - s < min_points:
            small += 1
            continue
        trees[int(lab)] = points[order[s:e]]
    if small:
        logger.debug(f"ignored {small} instances with < {min_points} points")
    return trees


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


def process_cloud(
    xyz: np.ndarray,
    classification: np.ndarray | None,
    gp: GroundParams,
    sp: SegmentParams,
    fp: FitParams,
    keep_points: bool = False,
    center_hints: np.ndarray | None = None,
) -> list[TreeRecord]:
    """
    The per-cloud stages: ground, height normalization, tree segmentation and the fit, with the
    overhead context for the roof and crown checks.

    :raises StageError: ``segment`` when no tree instances are found.
    """
    ground, non_ground = segment_ground(xyz, gp, classification)
    normalized = normalize_heights(ground, non_ground, gp)
    pts, labels = segment_trees(normalized, sp)
    trees = group_trees(pts, labels, sp.min_tree_points)
    if not trees:
        raise StageError("segment", "no tree instances found; check segment.k / segment.beta / min_z")
    wanted = fp.reject_roof_posts or fp.canopy_fallback
    overhead = OverheadIndex(normalized, non_ground[:, 2]) if wanted else None
    del normalized
    return fit_trees(
        trees, ground, fp, gp, keep_points=keep_points, overhead=overhead,
        center_hints=center_hints,
    )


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
    if top >= 4.0 and crown_share < 0.20:
        return (
            f"bare column to {top:.1f} m with almost nothing around it ({crown_share:.0%}): "
            "a pole or a dead snag? (or a tall trunk whose crown is above the scanner's view)"
        )
    if top < 3.6 and dbh >= 0.30 and crown_share < 0.2:
        return (
            f"only {top:.1f} m tall for a {dbh * 100:.0f} cm DBH: a shrub, or a small tree's "
            "crown cut at breast height? (DBH probably not a trunk's)"
        )
    return ""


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
    hints = np.asarray(center_hints, dtype=float) if center_hints is not None else np.empty((0, 2))
    if hints.ndim != 2 or hints.shape[1] != 2:
        raise ValueError(f"center_hints must have shape (N, 2), got {hints.shape}")
    hint_for: dict[int, tuple[float, float] | None] = {}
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
    records: list[TreeRecord] = []
    t0 = time.perf_counter()
    n = len(trees)
    items = sorted(trees.items())

    def _idw(x: float, y: float) -> float:
        return float(
            interpolate_ground_z(
                ground, np.array([[x, y]]), k=gp.idw_k, p=gp.idw_p, rmax=gp.idw_rmax,
                kdtree=ground_tree,
            )[0]
        )

    def _ground_lift(sf) -> float:
        """How far the terrain model lies above the ground around this trunk (m)."""
        x, y = sf.center_x, sf.center_y
        lift = _idw(x, y) - ring_ground_level(ground, ground_tree, x, y, sf.radius)
        # a larger step is a ditch, a wall or a hole: ground_check_tolerance deals with it
        return lift if np.isfinite(lift) and 0.005 < abs(lift) <= 0.5 else 0.0

    def _measure(tid, pts):
        """The stem fit, repeated above the ground around the trunk: (fit, lift, first circle)."""
        hint = hint_for.get(tid)
        sf = fit_stem(pts, fit, seed_offset=tid, center_hint=hint)
        first = (sf.center_x, sf.center_y, sf.radius)
        lift = _ground_lift(sf) if fit.trunk_ground_ring else 0.0
        if lift:
            shifted = pts.copy()
            shifted[:, 2] += lift
            try:
                sf = fit_stem(shifted, refit_params(sf, fit), seed_offset=tid, center_hint=hint)
            except FitError as exc:
                logger.debug(f"tree {tid}: kept the fit above the unlevelled ground: {exc}")
                lift = 0.0
        return sf, lift, first

    def _without_limbs(tid, pts):
        """Second try for a rejected cluster: (fit, lift, first circle, trunk points) or None."""
        # removing points cannot help a cluster that has too few of them at breast height
        if len(band_points(pts, fit)) < fit.min_band_points:
            return None
        try:
            keep = rain.trunk_points(pts, fit.rain_cutoff_deg)
            if keep.all():
                return None
            sf, lift, first = _measure(tid, pts[keep])
            rain.require_clear_view(sf, fit)
        except FitError as exc:
            logger.debug(f"tree {tid}: also rejected without its limb points: {exc}")
            return None
        except Exception:  # an extra try must not replace the reason of the first one
            logger.exception(f"tree {tid}: unexpected error during limb removal")
            return None
        return sf, lift, first, keep

    def _fit(item):
        """(fit or None, why it was rejected at first, ground lift, first circle, trunk points)"""
        tid, pts = item
        try:
            try:
                sf, lift, first = _measure(tid, pts)
                return sf, "", lift, first, None
            except FitError as exc:
                reason = str(exc)
            retry = _without_limbs(tid, pts) if fit.rain_retry else None
            if retry is None:
                return None, reason, 0.0, None, None
            sf, lift, first, keep = retry
            return sf, reason, lift, first, keep
        except Exception as exc:  # unexpected numeric failure: log with traceback, keep going
            logger.exception(f"tree {tid}: unexpected error during fit")
            return None, f"internal error: {type(exc).__name__}: {exc}", 0.0, None, None

    # the fits are independent and spend their time in numpy (which releases the GIL)
    n_workers = max(1, min(workers or 8, os.cpu_count() or 1, n or 1))
    if n_workers > 1:
        from concurrent.futures import ThreadPoolExecutor

        with ThreadPoolExecutor(n_workers) as pool:
            fits = []
            for i, res in enumerate(pool.map(_fit, items)):
                fits.append(res)
                if progress:
                    progress(i / max(n, 1), f"fitting trees ({i + 1}/{n})")
    else:
        fits = []
        for i, item in enumerate(items):
            if progress:
                progress(i / max(n, 1), f"fitting tree {item[0]} ({i + 1}/{n})")
            fits.append(_fit(item))

    # what is overhead is judged at the first fit: a few cm flip borderline roofs otherwise
    for (tid, pts), (sf, reason, lift, first, trunk) in zip(items, fits):
        rejected_at_first = reason if trunk is not None else ""
        if lift:  # heights above the ground around the trunk
            pts = pts.copy()
            pts[:, 2] += lift
        # provisional position: centroid of band points (or all points)
        band = pts[np.abs(pts[:, 2] - fit.breast_height) <= fit.band_half_width]
        ref = band if len(band) else pts
        cx, cy = float(np.median(ref[:, 0])), float(np.median(ref[:, 1]))
        if sf is not None:
            cx, cy = sf.center_x, sf.center_y
        if sf is not None and overhead is not None and fit.reject_non_stems and fit.reject_roof_posts:
            rc = overhead.roof(*first, fit.breast_height + 0.5, seed=tid)
            if rc is not None:
                logger.debug(
                    f"tree {tid}: roof check layer {rc.layer_fraction:.2f} span {rc.span:.2f} "
                    f"at {rc.plane_height:.1f} m"
                )
            if rc is not None and rc.is_roof(fit.roof_layer_fraction, fit.roof_min_span):
                reason = (
                    f"under a roof: {rc.layer_fraction:.0%} of the material around "
                    f"{rc.plane_height:.1f} m above it lies on one smooth plane "
                    "(a post of a shed, carport or pole barn?)"
                )
                sf = None
        street = False
        if sf is not None and overhead is not None and fit.reject_non_stems:
            reason_ = _street_object(overhead, sf, fit)
            if reason_:
                reason, sf, street = reason_, None, True
        column = (float("nan"), float("nan"))
        if sf is not None and overhead is not None and fit.reject_non_stems:
            column = overhead.column_profile(*first)
            kind, msg = column_check(column[0], column[1], sf.dbh, fit)
            action = {"pole": fit.pole_action, "short": fit.short_action}.get(kind, "off")
            if action == "reject":
                reason = "rejected: " + msg
                sf = None
            elif action == "flag":
                sf.warnings.append(msg)

        gz = _idw(cx, cy) - lift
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
            off = ground_offset(ground, ground_tree, cx, cy, gz)
            rec.extra["ground_offset_m"] = round(off, 2) if np.isfinite(off) else ""
            tol = fit.ground_check_tolerance
            if tol > 0 and np.isfinite(off) and abs(off) > tol:
                if fit.correct_ground_offset:
                    shifted = pts.copy()
                    shifted[:, 2] += off  # shift from biased gz to local 3 m L1 plane (gz - off)
                    try:
                        sf_corr = fit_stem(
                            shifted if trunk is None else shifted[trunk], refit_params(sf, fit),
                            seed_offset=tid, center_hint=hint_for.get(tid),
                        )
                        if trunk is not None:
                            rain.require_clear_view(sf_corr, fit)
                        sf = sf_corr
                        rec.ground_z = gz - off
                        rec.bh_elevation = rec.ground_z + fit.breast_height
                        rec.x, rec.y = sf.center_x, sf.center_y
                        sf.notes.append(
                            f"ground corrected by {-off:+.2f} m to local 3 m plane"
                        )
                    except FitError:
                        sf.warnings.append(
                            f"ground under this stem is {abs(off):.1f} m {'below' if off < 0 else 'above'} "
                            "the ground around it (within 3 m): breast height, and so the DBH, may be "
                            "taken at the wrong level"
                        )
                else:
                    sf.warnings.append(
                        f"ground under this stem is {abs(off):.1f} m {'below' if off < 0 else 'above'} "
                        "the ground around it (within 3 m): breast height, and so the DBH, may be "
                        "taken at the wrong level"
                    )
        if trunk is not None:
            if sf is None:  # the second try ended as a post, a wall or a roof: still rejected
                logger.debug(f"tree {tid}: rejected without its limb points too: {reason}")
                reason, street = rejected_at_first, False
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
                        f"metric '{m.name}' failed on tree {tid}: {type(exc).__name__}: {exc}"
                    )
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
    if fit.rain_retry:
        n_rain = sum(is_recovered(r) for r in records)
        logger.info(f"limb removal recovered {n_rain} rejected clusters; review them (rain_filtered)")
    return records


def is_recovered(record: TreeRecord) -> bool:
    """A tree that fitted only after its limb points were removed (rain.py)."""
    return record.fitted and record.extra.get("rain_filtered") == "yes"


def dedupe_stems(records: list[TreeRecord]) -> list[TreeRecord]:
    """
    Drop duplicate estimates of one stem (its points were split across two clusters).

    Two real stems cannot overlap at breast height, so when one fitted centre lies inside
    another fitted circle, only the estimate with more band inliers is kept. A tree recovered
    by limb removal gives way to a normally fitted one that it overlaps at all.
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


def export_records(
    records: Sequence[TreeRecord],
    output_dir: Path,
    formats: Sequence[str],
    context: ExportContext,
    stem: str = "trees",
    options: dict[str, dict] | None = None,
    metadata: bool = True,
    errors: list[str] | None = None,
) -> list[Path]:
    """
    Run each requested exporter. A failing exporter is logged and the rest still run; pass a
    list as ``errors`` to learn which failed (``"<format>: <reason>"``).

    With ``metadata`` also writes ``<stem>.prj`` (when the CRS WKT is known) and
    ``run.json``: inputs, units, CRS, parameters, summary, and every output's size and
    SHA-256, so results can be traced and verified later.
    """
    load_plugins()
    options = options or {}
    crown_fit = airborne_crown_fit_check(records)
    if crown_fit:
        # exported copies carry the caveat in `message`; the caller's records are not changed
        logger.warning(airborne_suggestion(crown_fit))
        records = [
            replace(r, message=f"{r.message}; {AIRBORNE_ROW_NOTE}" if r.message else AIRBORNE_ROW_NOTE)
            if r.fitted else r
            for r in records
        ]
    written, outputs = [], []
    errors = [] if errors is None else errors
    for fmt in formats:
        try:
            exp = registry.exporter(fmt)
            path = Path(output_dir) / f"{stem}{exp.extension}"
            out = exp.export(records, path, context, **options.get(fmt, {}))
            written.append(out)
            outputs.append(
                {"exporter": fmt, "options": options.get(fmt, {}), "file": Path(out).name}
            )
        except Exception as exc:
            logger.error(f"export '{fmt}' failed: {type(exc).__name__}: {exc}")
            errors.append(f"{fmt}: {exc}")
    if errors and not written:
        raise StageError("export", "; ".join(errors))
    if metadata:
        written += _write_metadata(records, Path(output_dir), stem, context, outputs, errors)
    return written


def _sha256(path: Path) -> str:
    import hashlib

    h = hashlib.sha256()
    with path.open("rb") as fh:
        for block in iter(lambda: fh.read(1 << 20), b""):
            h.update(block)
    return h.hexdigest()


def software_version() -> str:
    try:
        from importlib.metadata import version

        return version("forest_inventory_pipeline")
    except Exception:
        from . import __version__

        return __version__


def _write_metadata(
    records, output_dir: Path, stem: str, context: ExportContext, outputs, errors
) -> list[Path]:
    import datetime
    import json
    import platform

    from .plugins import atomic_write

    extra: list[Path] = []
    if context.crs_wkt:
        prj = output_dir / f"{stem}.prj"
        with atomic_write(prj, "w", encoding="utf-8") as fh:
            fh.write(context.crs_wkt)
        extra.append(prj)
        outputs.append({"exporter": "prj", "file": prj.name})
    excl = exclusions.excluded_in(records)
    if excl:
        # the review travels with the results; `fip inventory --exclusions` reapplies it
        path = exclusions.save(output_dir / exclusions.FILE_NAME, excl, source=context.source)
        extra.append(path)
        outputs.append({"exporter": "exclusions", "file": path.name})
    for o in outputs:
        f = output_dir / o["file"]
        if f.exists():
            o["bytes"] = f.stat().st_size
            o["sha256"] = _sha256(f)
    s = summarize(records)
    meta = {
        "software": {
            "name": "LiDAR Tree Inventory",
            "version": software_version(),
            "python": platform.python_version(),
            "platform": platform.platform(),
        },
        "created_utc": datetime.datetime.now(datetime.timezone.utc).isoformat(timespec="seconds"),
        "source": context.source,
        "output_units": context.units,
        "crs": context.crs,
        "breast_height_m": context.breast_height,
        "confidence": context.confidence,
        "summary": s,
        "outputs": outputs,
        "errors": errors,
        "parameters": context.parameters,
    }
    crown_fit = airborne_crown_fit_check(records)
    if crown_fit:
        meta["warnings"] = [
            dict(code="airborne_crown_fit", **crown_fit, advice=airborne_suggestion(crown_fit))
        ]
    path = output_dir / "run.json"
    with atomic_write(path, "w", encoding="utf-8") as fh:
        json.dump(meta, fh, indent=2, default=str)
    logger.info(f"run metadata written: {path}")
    return extra + [path]


def context_for(
    source: str,
    fit: FitParams,
    units: str = "m",
    crs: str | None = None,
    crs_wkt: str | None = None,
    **params,
) -> ExportContext:
    from .units import normalize_unit

    return ExportContext(
        source=source,
        units=normalize_unit(units),
        crs=crs,
        crs_wkt=crs_wkt,
        breast_height=fit.breast_height,
        confidence=fit.confidence,
        parameters={
            "fit": fit.to_dict(),
            **{
                k: asdict(v) if hasattr(v, "__dataclass_fields__") else v for k, v in params.items()
            },
        },
    )
