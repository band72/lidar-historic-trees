"""
Interactive tree inventory: find trees, fit stems, DBH with confidence intervals.

Run with ``fip app`` (or ``streamlit run`` on this file).

Interaction model
-----------------
- Slow stages (loading, ground segmentation, tree segmentation) live in a form and run
  only when "Run tree extraction" is pressed; results are kept in the session.
- Stem fitting is fast, so its parameters are live sliders: every change refits all trees
  (cached per parameter set) and every chart, table and export updates immediately.
"""

from __future__ import annotations

import hashlib
from html import escape
import io
import json
import tempfile
import time
from dataclasses import asdict
from pathlib import Path

import numpy as np
import pandas as pd
import plotly.graph_objects as go
import streamlit as st

from forest_inventory_pipeline import exclusions as excl
from forest_inventory_pipeline import inventory as inv
from forest_inventory_pipeline import profiles as site_profiles
from forest_inventory_pipeline.calibration import _to_metres, calibrate
from forest_inventory_pipeline.errors import FIPError
from forest_inventory_pipeline.plugins import load_plugins, registry
from forest_inventory_pipeline.records import (
    STATUS_ADDED,
    STATUS_FAILED,
    STATUS_OK,
    STATUS_WARNING,
)
from forest_inventory_pipeline.synthetic import make_plot
from forest_inventory_pipeline.traits.dbh.robust_fit import FitParams, band_points, residuals
from forest_inventory_pipeline.units import (
    LABELS,
    to_metres,
)
from forest_inventory_pipeline.utils import logger

from forest_inventory_pipeline.app.file_browser import browse, load_prefs, save_pref
from forest_inventory_pipeline.app.geo_panels import drive_panel, georef_panel
from forest_inventory_pipeline.app.profile_panel import profile_save_panel, sidebar_profile
from forest_inventory_pipeline.app.styles import (
    CATEGORY_STYLE,
    NOT_MEASURED,
    SERIES_ESTIMATE,
    SERIES_TRUTH,
    STATUS_STYLE,
    DisplayUnits,
    map_category,
)


def _log_dir() -> Path:
    """Per-user log folder for installed (frozen) builds; ./fip_output when run from source."""
    import os
    import sys

    if os.environ.get("FIP_HOME"):
        return Path(os.environ["FIP_HOME"]) / "logs"
    if getattr(sys, "frozen", False):
        if sys.platform == "win32":
            base = Path(os.environ.get("LOCALAPPDATA", Path.home() / "AppData" / "Local"))
            return base / "LiDARTreeInventory" / "logs"
        base = Path(os.environ.get("XDG_STATE_HOME", Path.home() / ".local" / "state"))
        return base / "lidar-tree-inventory" / "logs"
    return Path.cwd() / "fip_output"


def app_version() -> str:
    """Installed VERSION file, falling back to package metadata for source runs."""
    import sys
    from importlib.metadata import PackageNotFoundError, version

    version_file = Path(sys.executable).resolve().parent / "VERSION"
    try:
        installed = version_file.read_text(encoding="utf-8").strip()
        if installed:
            return installed
    except OSError:
        pass
    try:
        return version("forest_inventory_pipeline")
    except PackageNotFoundError:
        return "development"


LOG_DIR = _log_dir()
LOG_FILE = LOG_DIR / "app.log"

U = DisplayUnits("m")  # replaced in main() from the sidebar choice



# --------------------------------------------------------------------------- setup


@st.cache_resource
def _init() -> bool:
    logger.configure(level="info", log_file=LOG_FILE)
    load_plugins()
    logger.info("web app started")
    return True


def _fail(stage: str, exc: Exception) -> None:
    """Show a pipeline error to the user and log it (traceback for unexpected ones)."""
    if isinstance(exc, FIPError):
        logger.error(f"{stage}: {exc}")
        st.error(f"**{stage} failed:** {exc}")
    else:
        logger.exception(f"{stage}: unexpected error")
        st.error(
            f"**{stage} failed unexpectedly:** {type(exc).__name__}: {exc}. Details are in the log tab."
        )


# --------------------------------------------------------------------------- cached stages


@st.cache_data(show_spinner=False, max_entries=4)
def load_source(
    kind: str,
    key: str,
    path: str,
    reader_opts: tuple,
    demo: tuple,
    _upload: bytes | None,
    units: str = "auto",
    crop: str = "",
):
    """Return (LoadedCloud, truth or None). ``key`` identifies the source for caching."""
    if kind == "demo":
        n_trees, seed = demo
        plot = make_plot(n_trees=n_trees, seed=seed)
        cloud = inv.LoadedCloud(
            xyz=plot.points,
            classification=None,
            units="m",
            crs=None,
            crs_wkt=None,
            sources=[f"demo plot ({n_trees} trees, seed {seed})"],
        )
        return cloud, plot.truth
    opts = dict(reader_opts)
    if kind == "upload":
        suffix = Path(path).suffix
        with tempfile.NamedTemporaryFile(suffix=suffix, delete=False) as fh:
            fh.write(_upload)
            tmp = fh.name
        try:
            cloud = inv.load_cloud(tmp, units=units, crop=crop or None, **opts)
            cloud.sources = [path]
            return cloud, None
        finally:
            Path(tmp).unlink(missing_ok=True)
    return inv.load_cloud(path, units=units, crop=crop or None, **opts), None


def run_segmentation(
    cloud, gp: inv.GroundParams, sp: inv.SegmentParams, progress, mode: str = "stem_inventory"
) -> dict:
    t0 = time.perf_counter()
    points = cloud.xyz
    # stop now, not when the system kills the app minutes later (2022-03-08: six segments,
    # 233 M points, killed while clustering at 40 GB)
    inv.check_memory(len(points))
    progress.progress(0.05, "ground segmentation…")
    ground, non_ground = inv.segment_ground(points, gp, cloud.classification)
    progress.progress(0.35, "height normalization…")
    normalized = inv.normalize_heights(ground, non_ground, gp)
    progress.progress(0.5, "tree segmentation (quickshift++)…")
    pts, labels = inv.segment_trees(normalized, sp)
    trees = inv.group_trees(pts, labels, sp.min_tree_points)
    if not trees:
        raise inv.StageError(
            "segment", "no tree instances found; try a smaller beta, a smaller k or a lower min_z"
        )
    overhead = None
    if mode == "stem_inventory":
        progress.progress(0.9, "indexing what is above the stems (roof check)…")
        overhead = inv.OverheadIndex(normalized, non_ground[:, 2])
    progress.progress(1.0, f"found {len(trees)} candidate trees")
    run_id = hashlib.sha1(f"{time.time()}{len(points)}".encode()).hexdigest()[:10]
    return dict(
        run_id=run_id,
        ground=ground,
        trees=trees,
        overhead=overhead,
        seconds=time.perf_counter() - t0,
        gp=gp,
        sp=sp,
        extent=points.max(0) - points.min(0),
        units=cloud.units,
        crs=cloud.crs,
        crs_wkt=cloud.crs_wkt,
        sources=cloud.sources,
        classified=cloud.classification is not None,
    )


def canopy_peak_centers(trees: dict[int, np.ndarray]) -> np.ndarray:
    """Robust XY centers from each canopy candidate's highest 2% of returns."""
    centers = []
    for points in trees.values():
        if len(points) == 0:
            continue
        peak = points[:, 2] >= np.percentile(points[:, 2], 98)
        centers.append(np.median(points[peak, :2], axis=0))
    return np.asarray(centers, dtype=float).reshape(-1, 2)


def run_tiled_canopy_screen(
    inputs, gp: inv.GroundParams, sp: inv.SegmentParams, progress,
    *, units: str = "auto", tile_size: float = 200.0, overlap: float = 20.0,
    reader_options: dict | None = None,
) -> dict:
    """Screen LAS/LAZ inputs in overlapping tiles and merge candidates by core ownership.

    LAS tiles are cropped while reading, so large airborne files never have to be loaded
    as one in-memory point array. Each canopy candidate is emitted by the tile whose core
    contains its XY median; the surrounding overlap supplies context at tile boundaries.
    """
    from forest_inventory_pipeline import tiling
    from forest_inventory_pipeline.errors import InputDataError

    t0 = time.perf_counter()
    probe = tiling.cloud_extent(inputs, units)
    if probe is None:
        raise InputDataError("automatic canopy tiling requires LAS/LAZ input files")
    extent, source_units = probe
    tiles = tiling.plan_tiles(extent, tile_size, overlap)
    boxes = tiling._file_boxes(inputs, source_units)
    meta = tiling.input_metadata(inputs) or {}
    candidates: list[tuple[str, np.ndarray]] = []
    total_points = 0
    skipped = 0
    classified = False
    logger.info(
        f"airborne canopy auto-tiling: {len(tiles)} tiles, {tile_size:g} m cores, "
        f"{overlap:g} m overlap"
    )
    for index, tile in enumerate(tiles, start=1):
        progress.progress((index - 1) / len(tiles), f"reading canopy tile {index}/{len(tiles)}…")
        files = [p for p, box in boxes if tiling._overlaps(box, tile.buffered)]
        if not files:
            skipped += 1
            continue
        try:
            cloud = inv.load_cloud(
                files, units=units, crop=tiling.crop_box(tile, source_units),
                **(reader_options or {}),
            )
        except (InputDataError, inv.StageError) as exc:
            if tiling._empty_tile(exc):
                skipped += 1
                continue
            raise
        total_points += len(cloud.xyz)
        classified |= cloud.classification is not None

        class TileProgress:
            def progress(self, fraction, text):
                overall = (index - 1 + float(fraction)) / len(tiles)
                progress.progress(overall, f"tile {index}/{len(tiles)}: {text}")

        tile_seg = run_segmentation(cloud, gp, sp, TileProgress(), mode="airborne_screen")
        # The tile buffer gives edge crowns context. Assign each candidate to one tile by
        # its canopy-point median, avoiding duplicate results from neighbouring buffers.
        x0, y0, x1, y1 = tile.core
        for points in tile_seg["trees"].values():
            peak = points[:, 2] >= np.percentile(points[:, 2], 98)
            x, y = np.median(points[peak, :2], axis=0)
            owns_x = (tile.col == 0 or x >= x0) and (tile.last_col or x < x1)
            owns_y = (tile.row == 0 or y >= y0) and (tile.last_row or y < y1)
            if owns_x and owns_y:
                candidates.append((tile.name, points))
        logger.info(
            f"canopy tile {tile.name}: {len(cloud.xyz):,} points, "
            f"{len(tile_seg['trees'])} local candidates, {len(candidates)} core-owned candidates"
        )
    # A crown close to a tile edge can have slightly different medians in adjacent
    # buffered runs. Merge only cross-tile candidates whose centers nearly coincide;
    # keep same-tile close candidates separate so dense stands are not collapsed.
    trees: dict[int, np.ndarray] = {}
    if candidates:
        from scipy.spatial import cKDTree

        centers = np.asarray([
            np.median(points[points[:, 2] >= np.percentile(points[:, 2], 98), :2], axis=0)
            for _, points in candidates
        ])
        center_tree = cKDTree(centers)
        selected: list[int] = []
        selected_set: set[int] = set()
        for i in sorted(range(len(candidates)), key=lambda q: -len(candidates[q][1])):
            duplicate = any(
                j in selected_set and candidates[i][0] != candidates[j][0]
                for j in center_tree.query_ball_point(centers[i], 1.5)
            )
            if not duplicate:
                selected.append(i)
                selected_set.add(i)
        trees = {
            new_id: candidates[index][1]
            for new_id, index in enumerate(sorted(selected), start=1)
        }
    if not trees:
        raise InputDataError("no canopy candidates were found in any tile")
    progress.progress(1.0, f"merged {len(trees)} canopy candidates from {len(tiles)} tiles")
    return dict(
        run_id=hashlib.sha1(f"{time.time()}{total_points}".encode()).hexdigest()[:10],
        trees=trees, ground=None, overhead=None, seconds=time.perf_counter() - t0,
        gp=gp, sp=sp, extent=np.array([extent[2]-extent[0], extent[3]-extent[1], 0.0]),
        units=source_units, crs=meta.get("crs"), crs_wkt=meta.get("crs_wkt"),
        sources=meta.get("sources", [str(inputs)]), classified=classified,
        n_points=total_points, tile_count=len(tiles), skipped_tiles=skipped,
    )


def run_tiled_stem_inventory(
    inputs, gp: inv.GroundParams, sp: inv.SegmentParams, fp: FitParams, progress,
    *, units: str = "auto", tile_size: float = 200.0, overlap: float = 20.0,
    reader_options: dict | None = None, progress_offset: float = 0.0,
    progress_scale: float = 1.0, center_hints: np.ndarray | None = None,
) -> dict:
    """Fit and merge stem records from overlapping LAS/LAZ tiles."""
    from forest_inventory_pipeline import tiling
    from forest_inventory_pipeline.errors import InputDataError

    probe = tiling.cloud_extent(inputs, units)
    if probe is None:
        raise InputDataError("automatic stem tiling requires LAS/LAZ input files")
    extent, source_units = probe
    meta = tiling.input_metadata(inputs) or {}

    class StemProgress:
        def progress(self, fraction, text):
            progress.progress(progress_offset + progress_scale * float(fraction), text)

    records, summaries = tiling.run_tiled(
        inputs,
        tile_size,
        overlap,
        gp,
        sp,
        fp,
        units=units,
        reader_options=reader_options or {},
        keep_points=True,
        center_hints=center_hints,
        progress=StemProgress().progress,
    )


    return dict(
        run_id=hashlib.sha1(f"stem:{time.time()}:{len(records)}".encode()).hexdigest()[:10],
        trees={},
        tiled_records=records,
        run_fit=asdict(fp),
        tile_summaries=summaries,
        tile_count=len(summaries),
        gp=gp,
        sp=sp,
        ground=None,
        overhead=None,
        seconds=sum(float(s["seconds"]) for s in summaries),
        extent=np.array([extent[2]-extent[0], extent[3]-extent[1], 0.0]),
        units=source_units,
        crs=meta.get("crs"),
        crs_wkt=meta.get("crs_wkt"),
        sources=meta.get("sources", [str(inputs)]),
        classified=True,
        n_points=sum(int(s["points"]) for s in summaries),
    )


def run_stem_inventory_cloud(
    cloud, gp: inv.GroundParams, fp: FitParams, center_hints: np.ndarray | None = None
) -> list:
    """Run a separate 1–4 m stem segmentation and DBH fit on a loaded crop."""
    return inv.process_cloud(
        cloud.xyz,
        cloud.classification,
        gp,
        inv.SegmentParams(),
        fp,
        keep_points=True,
        center_hints=center_hints,
    )


@st.cache_resource(show_spinner=False, max_entries=16)
def fit_all(run_id: str, fit_dict: dict, _seg: dict):
    """Cached on (segmentation run, fit parameters); results are shared, not copied, so
    callers must not mutate them. The underscore argument is not hashed."""
    fp = FitParams(**fit_dict)
    return inv.fit_trees(_seg["trees"], _seg["ground"], fp, _seg["gp"], overhead=_seg.get("overhead"))


# --------------------------------------------------------------------------- sidebar


def sidebar_source():
    st.sidebar.header("1 · Point cloud")
    kind = st.sidebar.radio(
        "Source",
        ["demo", "path", "upload"],
        horizontal=True,
        format_func={"demo": "Demo plot", "path": "Choose file", "upload": "Upload"}.get,
        help="Demo generates a synthetic plot with known DBH so you can see how accurate the CIs are.",
    )
    path, upload, demo, reader_opts = "", None, (25, 0), {}
    if kind == "demo":
        c1, c2 = st.sidebar.columns(2)
        demo = (c1.number_input("Trees", 1, 200, 25), c2.number_input("Seed", 0, 10_000, 0))
        key = f"demo:{demo}"
    elif kind == "path":
        exts = {e for r in registry.readers.values() for e in r.extensions if e != "/"}
        with st.sidebar.container(border=True):
            path = browse("input", mode="file", extensions=exts, pref_key="last_input_dir")
        key = f"path:{path}"
        if path:
            p = Path(path).expanduser()
            if not p.exists():
                st.sidebar.error("Path does not exist.")
            else:
                key += f":{p.stat().st_mtime_ns}"
                rdr = None
                if p.is_dir() and not (p / "metadata.yaml").exists():
                    try:
                        tiles = inv.expand_inputs(p)
                        st.sidebar.caption(
                            f"Folder: {len(tiles)} point cloud files will be merged."
                        )
                    except FIPError as exc:
                        st.sidebar.error(str(exc))
                else:
                    try:
                        rdr = registry.reader_for(p)
                    except FIPError as exc:
                        st.sidebar.error(str(exc))
                if rdr is not None and rdr.name == "rosbag":
                    with st.sidebar.expander("ROS bag options", expanded=True):
                        st.caption(rdr.description)
                        reader_opts["topic"] = st.text_input(
                            "PointCloud2 topic", "", help="Empty = auto when the bag has one."
                        )
                        reader_opts["target_frame"] = st.text_input(
                            "Target frame (via /tf)",
                            "",
                            help="e.g. map or odom. Empty = scans already in a world frame.",
                        )
                        reader_opts["every_nth"] = st.number_input(
                            "Use every n-th message", 1, 10_000, 1
                        )
                        reader_opts["max_messages"] = st.number_input(
                            "Max messages (0 = all)", 0, 1_000_000, 0
                        )
                        reader_opts["max_range"] = st.number_input(
                            "Max range (m, 0 = off)", 0.0, 500.0, 0.0
                        )
                        reader_opts["voxel_size"] = st.number_input(
                            "Dedup voxel (m)", 0.0, 0.5, 0.01, format="%.3f"
                        )
                        reader_opts["allow_sensor_frame"] = st.checkbox(
                            "Scans are from a static sensor", False
                        )
    else:
        f = st.sidebar.file_uploader(
            "Point cloud file",
            type=[
                e.lstrip(".")
                for r in registry.readers.values()
                for e in r.extensions
                if e not in ("/",)
            ],
        )
        if f is not None:
            upload, path = f.getvalue(), f.name
            key = f"upload:{f.name}:{hashlib.sha1(upload).hexdigest()}"
        else:
            key = "upload:none"
    units = "m"
    if kind != "demo":
        units = st.sidebar.selectbox(
            "Point cloud units",
            ["auto", "m", "ft", "us_ft"],
            format_func=lambda u: {
                "auto": "auto (from the file header, else metres)",
                "m": "metres",
                "ft": "feet (international)",
                "us_ft": "US survey feet",
            }[u],
            help="LAS files usually declare their units; feet are converted to metres on reading.",
        )
        crop = st.sidebar.text_input(
            "Crop (optional)",
            "",
            placeholder="xmin,ymin,xmax,ymax in file coordinates",
            help="Only process this box. LAS files are cropped while reading, so large files fit in memory.",
        ).strip()
        st.session_state["crop"] = crop
        key += f":crop={crop}"
        key += f":{units}"
    return kind, key, path, upload, demo, reader_opts, units


def sidebar_units(cloud_units: str) -> DisplayUnits:
    choice = (
        st.sidebar.segmented_control(
            "Display & export units",
            ["auto", "m", "ft", "us_ft"],
            default="auto",
            format_func=lambda u: {
                "auto": "same as cloud",
                "m": "m / cm",
                "ft": "ft / in",
                "us_ft": "US ft / in",
            }[u],
            help="Lengths in tables, charts and exports. DBH is shown in cm (metric) or inches (feet).",
        )
        or "auto"
    )
    if choice != "auto":
        return DisplayUnits(choice)
    if cloud_units == "auto":  # known once the file has been read
        cloud_units = (st.session_state.get("seg") or {}).get("units", "m")
    return DisplayUnits(cloud_units)


def sidebar_segmentation():
    st.sidebar.header("2 · Find trees")
    st.sidebar.caption("Slow stages: adjust, then press **Run tree extraction**.")
    with st.sidebar.form("segmentation"):
        mode = st.selectbox(
            "Workflow",
            ["stem_inventory", "airborne_screen"],
            key="s_workflow",
            format_func={
                "stem_inventory": "Stem inventory (DBH)",
                "airborne_screen": "Airborne canopy screening + DBH attempt",
            }.get,
            help="Airborne screening segments canopy returns for review. It does not estimate "
            "trunks from canopy points; enable the separate stem pass to calculate DBH where "
            "lower trunk returns are available.",
        )
        with st.expander("Ground (CSF)", expanded=False):
            cloth = st.slider(
                "Cloth resolution (m)",
                0.1,
                3.0,
                step=0.05,
                key="g_cloth",
                help="Coarser cloth bridges gaps; finer follows micro-relief.",
            )
            thresh = st.slider("Ground class threshold (m)", 0.05, 1.5, step=0.05, key="g_thresh")
            refine = st.slider(
                "Ground refinement tolerance (m)",
                0.05,
                1.0,
                step=0.01,
                key="g_refine",
                help="Points this far above the local terrain are not ground (removes stem bases from the terrain model).",
            )
            rigid = st.select_slider(
                "Rigidness", [1, 2, 3], key="g_rigid", help="1 = steep terrain, 3 = flat."
            )
            gsource = st.selectbox(
                "Ground source",
                ["auto", "csf", "classification"],
                key="g_source",
                format_func=lambda v: {
                    "auto": "auto (file's ground class if present, else CSF)",
                    "csf": "always run CSF",
                    "classification": "file's ground class (ASPRS 2)",
                }[v],
            )
        with st.expander("Segmentation (quickshift++)", expanded=True):
            air = mode == "airborne_screen"
            k = st.slider(
                "Neighbours k",
                10,
                400,
                step=10,
                value=50 if air else 150,
                key="s_k_air" if air else "s_k",
                help="Smaller k usually separates close canopy candidates more; larger k is "
                "less sensitive and may combine neighbouring crowns.",
            )
            beta = st.slider(
                "Density β",
                0.05,
                0.95,
                step=0.05,
                value=0.35 if air else 0.5,
                key="s_beta_air" if air else "s_beta",
                help="Higher → fewer, larger clusters.",
            )
            voxel = st.slider(
                "Voxel size (m)",
                0.02,
                0.5,
                step=0.01,
                value=0.5 if air else 0.15,
                key="s_voxel_air" if air else "s_voxel",
                help="Downsampling for clustering only; fitting uses full resolution.",
            )
            if mode == "airborne_screen":
                zr = st.slider(
                    "Canopy height range (m)", 0.0, 60.0, (5.0, 30.0), 0.5,
                    key="s_canopy_zr",
                    help="Height above ground used to segment canopy candidates. Adjust for the "
                    "canopy height in this site.",
                )
            else:
                zr = st.slider(
                    "Height slice (m)", 0.0, 15.0, (1.0, 4.0), 0.1,
                    key="s_zr",
                    help="Height above ground used for stem clustering; keep breast height inside this range.",
                )
            min_pts = st.slider(
                "Min points per tree", 10, 2000, step=10, value=50,
                key="s_minpts_air" if air else "s_minpts",
            )
        if mode == "airborne_screen":
            with st.expander("Large airborne LAS/LAZ files", expanded=True):
                auto_tile = st.checkbox(
                    "Automatically crop into tiles and merge candidates",
                    value=True,
                    key="s_air_auto_tile",
                    help="Reads LAS/LAZ in overlapping crops, screens each crop, then combines "
                    "candidates without loading the full cloud into memory. Used when no manual crop is set.",
                )
                tile_size = st.slider("Tile core size (m)", 50, 500, 200, 25, key="s_air_tile_size")
                overlap_max = max(10, min(80, tile_size // 2 - 5))
                tile_overlap = st.slider(
                    "Tile overlap (m)", 10, overlap_max,
                    min(20, overlap_max), 5, key="s_air_tile_overlap",
                )
                include_stems = st.checkbox(
                    "Also calculate stems and DBH where returns support it",
                    value=True,
                    key="s_air_include_stems",
                    help="Runs a separate low-height stem pass on the same tiles. Successful "
                    "fits are reported; unsupported stems stay in the results with a failure reason.",
                )
        else:
            with st.expander("Large LAS/LAZ files", expanded=False):
                auto_tile = st.checkbox(
                    "Automatically crop into tiles and merge stem results",
                    value=True,
                    key="s_stem_auto_tile",
                    help="Reads LAS/LAZ in overlapping crops and merges duplicate stem fits.",
                )
                tile_size = st.slider("Tile core size (m)", 50, 500, 200, 25, key="s_stem_tile_size")
                overlap_max = max(10, min(80, tile_size // 2 - 5))
                tile_overlap = st.slider(
                    "Tile overlap (m)", 10, overlap_max,
                    min(20, overlap_max), 5, key="s_stem_tile_overlap",
                )
            include_stems = False
        go_btn = st.form_submit_button("Run tree extraction", type="primary", width="stretch")
    gp = inv.GroundParams(
        cloth_resolution=cloth,
        class_threshold=thresh,
        rigidness=rigid,
        refine_tolerance=refine,
        source=gsource,
    )
    sp = inv.SegmentParams(
        k=k, beta=beta, voxel_size=voxel, min_z=zr[0], max_z=zr[1], min_tree_points=min_pts
    )
    return go_btn, gp, sp, mode, auto_tile, tile_size, tile_overlap, include_stems


def sidebar_fit(mode: str = "stem_inventory") -> FitParams | None:
    st.sidebar.header("3 · Stem fit settings")
    s = st.sidebar
    if mode == "airborne_screen":
        s.info(
            "Canopy peak centers are found first and used to seed a separate lower-height stem "
            "fit. The lower returns refine the center and determine DBH with a tapered model."
        )
    if U.feet:
        bh = float(
            to_metres(
                s.slider(
                    "Breast height (ft)",
                    3.0,
                    6.5,
                    4.5,
                    0.1,
                    help="4.5 ft in the US; 1.3 m (4.27 ft) in most other countries.",
                ),
                U.unit,
            )
        )
        hw = float(
            to_metres(
                s.slider(
                    "Band half-width (ft)",
                    0.2,
                    2.0,
                    0.8,
                    0.05,
                    help="Points within breast height ± this are used.",
                ),
                U.unit,
            )
        )
    else:
        bh = s.slider(
            "Breast height (m)",
            1.0,
            2.0,
            1.3,
            0.05,
            help="1.3 m in most of the world; 1.37 m (4.5 ft) in the US.",
        )
        hw = s.slider(
            "Band half-width (m)",
            0.05,
            0.6,
            0.25,
            0.01,
            help="Points within breast height ± this are used.",
        )
    conf = s.slider("Confidence level", 0.80, 0.99, 0.95, 0.01, format="%.2f")
    method = (
        s.segmented_control(
            "CI method",
            ["analytic", "bootstrap"],
            default="analytic",
            help="Analytic: cluster-robust (by angular sector), instant. Bootstrap: resamples stem sectors; slower, makes fewer assumptions.",
        )
        or "analytic"
    )
    st.session_state.setdefault("model_sd_cm", 0.5)
    st.session_state.setdefault("dbh_offset_d", 0.0)
    model_sd_cm = s.slider(
        "Systematic uncertainty (cm, 1 sd)",
        0.0,
        5.0,
        step=0.05,
        key="model_sd_cm",
        help="Error the point cloud can't reveal (non-circular stems, segmentation). Calibrate it in the Calibration tab.",
    )
    dbh_offset_d = s.slider(
        "DBH offset (cm)",  # cm in either display unit: the field calibration is in cm
        -2.0,
        2.0,
        step=0.1,
        key="dbh_offset_d",
        help="Added to every DBH and its interval, to remove a bias measured against tape "
        "measurements. Set it from the Calibration tab (Apply suggested DBH offset), not by eye. "
        "0 = no correction.",
    )
    dbh_offset_m = dbh_offset_d / 100.0
    with s.expander("Fitting details"):
        tol = st.slider("Inlier tolerance (cm)", 0.2, 10.0, step=0.1, key="f_tol")
        kernel = st.slider(
            "Robust kernel scale (cm)",
            0.5,
            20.0,
            step=0.5,
            key="f_kernel",
            help="Residuals far beyond this are down-weighted (branches, clutter).",
        )
        rmax = st.slider("Max DBH (cm)", 20, 400, step=5, key="f_rmax")
        tilt = st.slider("Max stem tilt (°)", 5.0, 45.0, step=0.5, key="f_tilt")
        iters = st.slider("RANSAC iterations", 100, 20000, 2000, 100)
        nboot = st.slider("Bootstrap resamples", 50, 2000, 200, 50, disabled=method != "bootstrap")
    with s.expander("Quality flags"):
        cov = st.slider(
            "Min arc coverage",
            0.0,
            1.0,
            step=0.05,
            key="f_cov",
            help="Stems scanned from fewer sides than this are flagged as warnings "
            "(half of the circumference = 0.5).",
        )
        ovality = st.slider(
            "Stem non-roundness (%, 1 sd)",
            0.0,
            15.0,
            step=0.5,
            key="f_ovality",
            help="Assumed (long - short) / (long + short) of stem cross-sections. A stem seen "
            "from one side cannot show whether it is round, so its interval is widened by this "
            "amount, more the less of the circumference was scanned. Raise it for fluted or "
            "buttressed species.",
        )
        relw = st.slider("Max CI width (% of DBH)", 1, 100, step=1, key="f_relw")
        inl = st.slider("Min inlier ratio", 0.0, 1.0, step=0.05, key="f_inl")
    with s.expander("Trunk check"):
        trunk_check = st.toggle(
            "Reject clusters that are not trunks",
            key="f_trunk",
            help="Shrubs, posts, walls and sparse scatter are rejected: a trunk must have most "
            "of its 1-2.5 m points on a hollow, continuous, dense surface.",
        )
        roof = st.toggle(
            "Reject posts under a roof",
            key="f_roof",
            disabled=not trunk_check,
            help="Posts of sheds, carports and pole barns look like trunks. Above them, the "
            "material lies on one smooth roof plane; above a tree it never does.",
        )
        st.slider(
            "Must reach above breast height (m)", 0.0, 5.0, step=0.1, key="f_minh",
            disabled=not trunk_check,
            help="Objects lower than breast height + this are low shrubs or stumps.",
        )
        st.slider(
            "Share of points on the trunk (1 m to crown)", 0.0, 1.0, step=0.05, key="f_dom",
            disabled=not trunk_check,
            help="Shrubs, walls and foliage spread far beyond a trunk surface.",
        )
        continuity = st.slider(
            "Minimum trunk continuity (%)",
            0,
            100,
            80,
            step=5,
            key="f_continuity",
            disabled=not trunk_check,
            help="Minimum share of 10 cm height slices between 1 m and the crown that must "
            "contain trunk-surface points. Lower values accept gaps more readily, but can "
            "also admit shrubs, clutter, or fragmented returns.",
        )
        st.slider(
            "Max. share of points filling the inside", 0.0, 1.0, step=0.05, key="f_interior",
            disabled=not trunk_check, help="Scanned from outside, a trunk is hollow.",
        )
        st.slider(
            "Trunk checked up to (m)", 1.5, 6.0, step=0.1, key="f_checktop",
            disabled=not trunk_check, help="Or to the crown base, if lower.",
        )
        density = st.slider(
            "Min. points per m² of trunk surface",
            0,
            2000,
            step=50,
            key="f_density",
            disabled=not trunk_check,
            help="Lower it for sparse scans (UAV, distant TLS: about 150). Too low lets sparse "
            "scatter through as large 'trees'.",
        )
        min_dbh = st.number_input(
            f"Minimum DBH ({U.dl}, 0 = off)",
            0.0,
            100.0,
            step=0.5,
            key="f_min_dbh",
            help="Stems thinner than this are not counted as trees (listed as failed with the "
            "reason). Many inventories use 7.5-12.7 cm (3-5 in); shrub stems are usually thinner, "
            "but so are young trees.",
        )
        min_dbh_m = min_dbh * (0.0254 if U.feet else 0.01)
    with s.expander("Pole and shrub checks"):
        st.selectbox(
            "Bare column (a pole, a snag, or a trunk whose crown is out of view)",
            ["flag", "reject", "off"], key="f_pole", disabled=not trunk_check,
            help="Flag: a warning to review. Reject: not counted. A vehicle lidar cannot tell "
            "a pole from a tall pine trunk whose crown is above its view: flag or off for pines.",
        )
        st.selectbox(
            "Short object with a large DBH (a shrub, or a small tree's crown)",
            ["flag", "reject", "off"], key="f_short", disabled=not trunk_check,
        )
    with s.expander("Partly seen stems"):
        complete = st.toggle(
            "Complete partly seen stems",
            key="f_complete",
            help="For stems seen from one side at breast height (or with too few points there), "
            "measure over a taller window so that other heights, seen from other sides, "
            "complete the circle. A taper term keeps the DBH at breast height. Helps when the "
            "scanner moved; cannot help if the same side is hidden at every height.",
        )
        max_hw = st.slider(
            "Tallest window (± m)" if not U.feet else "Tallest window (± ft)",
            0.3 if not U.feet else 1.0,
            1.2 if not U.feet else 4.0,
            0.75 if not U.feet else 2.5,
            0.05 if not U.feet else 0.1,
            disabled=not complete,
            help="How far above and below breast height the window may grow.",
        )
        if U.feet:
            max_hw = float(to_metres(max_hw, U.unit))
    with s.expander("Merged trees"):
        split = st.toggle(
            "Split clusters with several stems",
            key="f_split",
            help="Segmentation sometimes merges a small tree into a neighbour's cluster. "
            "This finds separate stems in the breast-height band and fits each one.",
        )
        gap = st.slider(
            "Stem gap (cm)",
            2,
            100,
            step=1,
            key="f_gap",
            disabled=not split,
            help="Points further apart than this (in XY, within the band) belong to different stems.",
        )
    try:
        return FitParams(
            breast_height=bh,
            band_half_width=hw,
            confidence=conf,
            ci_method=method,
            model_sd=model_sd_cm / 100,
            dbh_offset=float(max(-0.02, min(0.02, dbh_offset_m))),
            inlier_tolerance=tol / 100,
            kernel_scale=kernel / 100,
            max_radius=rmax / 200,
            max_tilt_deg=tilt,
            ransac_iterations=iters,
            n_bootstrap=nboot,
            min_arc_coverage=cov,
            ovality_sd=ovality / 100,
            complete_partial_stems=complete,
            reject_non_stems=trunk_check,
            reject_roof_posts=roof,
            min_top_above_breast_height=float(st.session_state["f_minh"]),
            min_stem_dominance=float(st.session_state["f_dom"]),
            min_stem_continuity=float(continuity) / 100,
            max_interior_fraction=float(st.session_state["f_interior"]),
            stem_check_top=float(st.session_state["f_checktop"]),
            pole_action=st.session_state["f_pole"],
            short_action=st.session_state["f_short"],
            min_surface_density=float(density),
            min_dbh=float(min_dbh_m),
            max_band_half_width=max(max_hw, hw),
            max_relative_ci_width=relw / 100,
            min_inlier_ratio=inl,
            split_stems=split,
            stem_gap=gap / 100,
            **st.session_state.get("profile_extra", {}),
        )
    except FIPError as exc:
        s.error(str(exc))
        return None


# --------------------------------------------------------------------------- views


def rejection_panel(records) -> None:
    """Why objects were rejected, by reason, with the setting to try."""
    why = inv.rejection_summary(records)
    if not why:
        return
    n = sum(r.status == STATUS_FAILED for r in records)
    with st.expander(f"Why {n} objects were rejected", expanded=False):
        st.caption(
            "Counts by reason, most common first. An object can be rejected for several "
            "reasons. Most rejected objects are not trees (shrubs, posts, walls, scatter): look "
            "at a few in *Tree detail* before loosening a setting."
        )
        failed = [r for r in records if r.status == STATUS_FAILED]
        st.caption(
            f"The Map tab shows all {len(failed):,} rejected candidates as red X markers; "
            "hover for each rejection reason and select one to inspect its points."
        )
        st.dataframe(
            pd.DataFrame([{"Reason": w["reason"], "Objects": w["count"],
                           "Setting to try": w["setting"]} for w in why]),
            hide_index=True,
            width="stretch",
        )


def stem_support_precheck(trees: dict[int, np.ndarray], fp: FitParams) -> dict:
    """Count candidate support in the DBH band and above it before running stem fits."""
    band_candidates = 0
    rising_candidates = 0
    band_points = 0
    for points in trees.values():
        z = points[:, 2]
        in_band = np.abs(z - fp.breast_height) <= fp.band_half_width
        n_band = int(in_band.sum())
        band_points += n_band
        if n_band >= fp.min_band_points:
            band_candidates += 1
            if np.percentile(z, 95) >= fp.breast_height + 0.3:
                rising_candidates += 1
    return {
        "candidates": len(trees),
        "band_points": band_points,
        "band_candidates": band_candidates,
        "rising_candidates": rising_candidates,
    }


def canopy_screen_panel(seg: dict) -> None:
    """Show canopy segmentation candidates without presenting them as measured trees."""
    st.subheader("Airborne canopy screening")
    st.warning(
        "These are height-slice clusters for review, not validated individual crowns or stem "
        "locations. DBH is calculated in a separate stem pass when returns support it; see the "
        "stem results below."
    )
    rows = []
    for tid, points in sorted(seg["trees"].items()):
        rows.append({
            "candidate": tid,
            "x": float(np.median(points[points[:, 2] >= np.percentile(points[:, 2], 98), 0])),
            "y": float(np.median(points[points[:, 2] >= np.percentile(points[:, 2], 98), 1])),
            "top_height_m": float(np.percentile(points[:, 2], 95)),
            "points": len(points),
        })
    df = pd.DataFrame(rows)
    if df.empty:
        st.info("No canopy candidates were found in the selected height range.")
        return
    df["x_display"] = U.L(df.x)
    df["y_display"] = U.L(df.y)
    c1, c2, c3 = st.columns(3)
    c1.metric("Canopy candidates", f"{len(df):,}")
    c2.metric("Median 95th-percentile height", f"{df.top_height_m.median():.1f} m")
    c3.metric("Selected height range", f"{seg['sp'].min_z:.1f}–{seg['sp'].max_z:.1f} m")
    fig = go.Figure(go.Scattergl(
        x=df.x_display,
        y=df.y_display,
        mode="markers",
        marker=dict(
            size=np.clip(np.sqrt(df.points) * 0.25, 5, 18),
            color=df.top_height_m,
            colorscale="Viridis",
            colorbar=dict(title="Top (m)"),
            showscale=True,
        ),
        customdata=np.c_[df.candidate, df.top_height_m, df.points],
        hovertemplate="Candidate %{customdata[0]}<br>95th percentile %{customdata[1]:.1f} m"
        "<br>%{customdata[2]} points<extra></extra>",
    ))
    fig.update_layout(
        height=560,
        xaxis_title=f"x ({U.ul})",
        yaxis_title=f"y ({U.ul})",
        yaxis_scaleanchor="x",
        yaxis_scaleratio=1,
        margin=dict(l=10, r=10, t=20, b=10),
    )
    st.plotly_chart(fig, width="stretch")
    st.dataframe(
        df[["candidate", "x_display", "y_display", "top_height_m", "points"]].rename(
            columns={"x_display": f"x ({U.ul})", "y_display": f"y ({U.ul})"}
        ),
        hide_index=True,
        width="stretch",
    )
    st.download_button(
        "Download canopy candidates CSV",
        df[["candidate", "x_display", "y_display", "top_height_m", "points"]]
        .rename(columns={"x_display": f"x_{U.unit}", "y_display": f"y_{U.unit}"})
        .to_csv(index=False),
        "canopy_candidates.csv",
        "text/csv",
    )


def stem_results_panel(seg: dict) -> None:
    """Show stem-fit results, including failed attempts, alongside airborne candidates."""
    st.subheader("Stem calculations (DBH)")
    records = seg.get("stem_records") or []
    if not records:
        if seg.get("stem_error"):
            st.error(f"Stem calculation pass could not complete: {seg['stem_error']}")
        else:
            st.info(
                "Stem calculation was not run. Enable **Also calculate stems and DBH where returns "
                "support it** and rerun extraction."
            )
        return
    fitted = [r for r in records if r.fitted]
    failed = len(records) - len(fitted)
    band_supported = sum(r.n_band_points >= (seg.get("stem_fit") or {}).get("min_band_points", 8) for r in records)
    coverage = (100.0 * len(fitted) / len(records)) if records else 0.0
    c1, c2, c3, c4 = st.columns(4)
    c1.metric("Stem candidates", f"{len(records):,}")
    c2.metric("DBH measured", f"{len(fitted):,}")
    c3.metric("Unmeasurable / rejected", f"{failed:,}")
    c4.metric("DBH fit coverage", f"{coverage:.1f}%")
    st.caption(
        f"{band_supported:,} of {len(records):,} stem candidates met the minimum breast-height "
        "return count. Coverage is the share of stem candidates with accepted DBH fits; stem "
        "candidates come from a separate pass and are not one-to-one IDs for canopy clusters."
    )
    if not fitted:
        st.warning(
            "No DBH passed the stem checks. Failed candidates remain in the table and CSV with "
            "their rejection reasons; this airborne cloud may not contain enough trunk returns "
            "near breast height."
        )
    df = pd.DataFrame([r.to_row(U.unit) for r in records])
    columns = [
        c for c in (
            "tree_id", "status", "x", "y", "dbh", "dbh_cm", "dbh_in", "ci_low", "ci_high",
            "n_band_points", "arc_coverage", "inlier_ratio", "message",
        ) if c in df
    ]
    st.dataframe(df[columns], hide_index=True, width="stretch")
    if failed and "message" in df:
        rejected = [i for i, record in enumerate(records) if not record.fitted]
        reasons = df.loc[rejected, "message"]
        common = reasons[reasons.astype(str).str.strip().ne("")].value_counts().head(3)
        if not common.empty:
            st.caption("Most common DBH rejection reasons: " + "; ".join(
                f"{count}× {reason}" for reason, count in common.items()
            ))
    st.download_button(
        "Download stem calculations CSV",
        df[columns].to_csv(index=False),
        "stem_calculations.csv",
        "text/csv",
    )


def _airborne_deliverables(seg: dict, gp: inv.GroundParams, sp: inv.SegmentParams, fp: FitParams):
    """Build a complete, reproducible airborne run bundle without implying canopy/stem ID matches."""
    import yaml

    canopy_rows = []
    for candidate, points in sorted(seg.get("trees", {}).items()):
        peak = points[:, 2] >= np.percentile(points[:, 2], 98)
        center = np.median(points[peak, :2], axis=0)
        canopy_rows.append({
            "candidate": candidate,
            f"x_{U.unit}": float(U.L(center[0])),
            f"y_{U.unit}": float(U.L(center[1])),
            "top_height_m": float(np.percentile(points[:, 2], 95)),
            "points": int(len(points)),
        })
    canopy_df = pd.DataFrame(canopy_rows, columns=[
        "candidate", f"x_{U.unit}", f"y_{U.unit}", "top_height_m", "points",
    ])
    stem_records = seg.get("stem_records") or []
    stem_df = pd.DataFrame([r.to_row(U.unit) for r in stem_records])
    fit_count = sum(r.fitted for r in stem_records)
    band_min = fp.min_band_points
    band_count = sum(r.n_band_points >= band_min for r in stem_records)
    summary = {
        "run_id": seg.get("run_id"),
        "software_version": app_version(),
        "source": seg.get("source", ""),
        "created_local": time.strftime("%Y-%m-%dT%H:%M:%S%z"),
        "input_points_processed": int(seg.get("n_points", 0)),
        "coordinate_units": U.unit,
        "crs": seg.get("crs"),
        "mode": "airborne canopy screening with separate stem/DBH pass",
        "canopy_candidates": len(canopy_df),
        "stem_candidates": len(stem_records),
        "dbh_measured": fit_count,
        "dbh_unmeasurable_or_rejected": len(stem_records) - fit_count,
        "dbh_fit_coverage_percent": round(100.0 * fit_count / len(stem_records), 2) if stem_records else None,
        "stem_candidates_with_minimum_breast_height_returns": band_count,
        "stem_pass_error": seg.get("stem_error") or None,
        "warning": "Canopy candidates and stem candidates are generated separately; their IDs do not identify the same trees.",
    }
    settings = {
        "profile": st.session_state.get("profile", site_profiles.DEFAULT),
        "ground": asdict(gp),
        "canopy_segmentation": asdict(sp),
        "stem_segmentation": asdict(seg.get("stem_sp") or inv.SegmentParams()),
        "fit": fp.to_dict(),
        "tiling": {
            "automatic": bool(seg.get("auto_tiled")),
            "tile_size_m": seg.get("tile_size"),
            "overlap_m": seg.get("tile_overlap"),
            "tile_count": seg.get("tile_count"),
            "skipped_tiles": seg.get("skipped_tiles", 0),
        },
    }
    entries = {
        "canopy_candidates.csv": canopy_df.to_csv(index=False),
        "stem_calculations.csv": stem_df.to_csv(index=False),
        "run_summary.json": json.dumps(summary, indent=2, default=str),
        "inventory.yaml": yaml.safe_dump(settings, sort_keys=False),
    }
    return entries, summary


def airborne_results_save_panel(seg: dict, gp: inv.GroundParams, sp: inv.SegmentParams, fp: FitParams) -> None:
    """Offer a single portable download and a folder export for both airborne result tables."""
    entries, summary = _airborne_deliverables(seg, gp, sp, fp)
    st.subheader("Complete airborne run deliverables")
    st.caption(
        "The bundle contains canopy candidates, every stem/DBH fit attempt (including failures), "
        "a coverage summary, and the settings used for this run."
    )
    archive = io.BytesIO()
    import zipfile
    with zipfile.ZipFile(archive, "w", compression=zipfile.ZIP_DEFLATED) as zf:
        for filename, content in entries.items():
            zf.writestr(filename, content)
    archive.seek(0)
    st.download_button(
        "Download complete run bundle (ZIP)", archive.getvalue(),
        f"airborne_run_{seg.get('run_id', 'results')}.zip", "application/zip",
        type="primary",
    )
    with st.expander("Save all deliverables to a folder", expanded=False):
        folder = browse("output", mode="dir", pref_key="last_output_dir")
        default_name = (Path(seg.get("input_path") or "airborne_run").stem + "_inventory")
        name = st.text_input("New subfolder for this run", default_name, key="airborne_output_name")
        if st.button("Save complete run", disabled=not folder or not name.strip(), key="save_airborne_run"):
            out = Path(folder) / name.strip()
            try:
                if out.exists() and any(out.iterdir()):
                    st.error(f"`{out}` already contains files. Choose a new subfolder to avoid overwriting a prior run.")
                else:
                    out.mkdir(parents=True, exist_ok=True)
                    for filename, content in entries.items():
                        (out / filename).write_text(content, encoding="utf-8")
                    save_pref("last_output_dir", str(folder))
                    st.success(f"Saved all deliverables to `{out}`")
                    logger.info(f"app: saved airborne run bundle {summary['run_id']} to {out}")
            except OSError as exc:
                _fail("Saving airborne results", exc)


def records_frame(records) -> pd.DataFrame:
    df = pd.DataFrame([r.to_row() for r in records])
    if df.empty:
        return df
    for c in ("dbh", "ci_low", "ci_high", "dbh_se"):
        df[c + "_d"] = U.D(df[c])
    return df


def to_display(df: pd.DataFrame) -> pd.DataFrame:
    """Scale coordinates/elevations from metres to the display unit (after truth matching)."""
    df = df.copy()
    for c in ("x", "y", "ground_z", "bh_elevation", "true_ground_z"):
        if c in df:
            df[c] = U.L(df[c])
    return df


def match_truth(df: pd.DataFrame, truth: list[dict] | None) -> pd.DataFrame:
    if not truth or df.empty:
        return df
    T = np.array([[t["x"], t["y"], t["dbh"], t["ground_z"]] for t in truth])
    d = np.hypot(
        T[:, 0][None] - df["x"].to_numpy()[:, None], T[:, 1][None] - df["y"].to_numpy()[:, None]
    )
    j = d.argmin(1)
    ok = d[np.arange(len(df)), j] < 0.5
    df = df.copy()
    df["true_dbh_d"] = np.where(ok, U.D(T[j, 2]), np.nan)
    df["true_ground_z"] = np.where(ok, T[j, 3], np.nan)
    df["covered"] = (df["true_dbh_d"] >= df["ci_low_d"]) & (df["true_dbh_d"] <= df["ci_high_d"])
    return df


def summary_row(df: pd.DataFrame, extent: np.ndarray, truth):
    fitted = df[~df.status.isin(NOT_MEASURED)]
    area_ha = max(extent[0] * extent[1], 1e-9) / 10_000
    ba = float(np.sum(np.pi * (fitted.dbh / 2) ** 2))
    cols = st.columns(5 if truth else 4)
    cols[0].metric(
        "Trees fitted",
        f"{len(fitted)} / {len(df)}",
        help=f"{(df.status == STATUS_OK).sum()} ok, {(df.status == STATUS_WARNING).sum()} with warnings, {(df.status == STATUS_FAILED).sum()} failed",
    )
    cols[1].metric("Mean DBH", f"{fitted.dbh_d.mean():.1f} {U.dl}" if len(fitted) else "—")
    cols[2].metric(
        "Basal area",
        f"{U.BA(ba / area_ha):.1f} {U.al}",
        help=f"{ba:.2f} m² over the {area_ha:.2f} ha bounding box",
    )
    cols[3].metric(
        "Median CI width",
        f"±{(fitted.ci_high_d - fitted.ci_low_d).median() / 2:.2f} {U.dl}" if len(fitted) else "—",
    )
    if truth:
        m = fitted.dropna(subset=["true_dbh_d"])
        if len(m):
            rmse = float(np.sqrt(np.mean((m.dbh_d - m.true_dbh_d) ** 2)))
            cols[4].metric(
                "vs truth",
                f"RMSE {rmse:.2f} {U.dl}",
                f"CI coverage {m.covered.mean():.0%}",
                delta_color="off",
                help=f"{len(m)} of {len(truth)} true trees matched",
            )


def _status_legend_traces(fig, df, x, y, sizes=None, hover=None):
    cat = map_category(df)
    for key, style in CATEGORY_STYLE.items():
        sub = df[cat == key]
        if sub.empty:
            continue
        fig.add_trace(
            go.Scatter(
                x=sub[x],
                y=sub[y],
                mode="markers",
                name=style["label"],
                marker=dict(
                    color=style["color"],
                    symbol=style["symbol"],
                    size=sizes(sub) if sizes else 10,
                    line=dict(width=2, color="rgba(252,252,251,0.9)"),
                    sizemode="diameter",
                ),
                customdata=sub[["tree_id"]].to_numpy(),
                hovertemplate=hover(sub) if hover else None,
                text=sub["hover"] if "hover" in sub else None,
            )
        )


def plot_map(df: pd.DataFrame, truth):
    fig = go.Figure()
    d = df.copy()
    d["hover"] = [
        f"<b>Tree {r.tree_id}</b> · {STATUS_STYLE[r.status]['label']}<br>"
        + (
            f"DBH {r.dbh_d:.1f} {U.dl} [{r.ci_low_d:.1f}–{r.ci_high_d:.1f}]<br>"
            if r.status not in NOT_MEASURED
            else f"{r.message}<br>"
        )
        + f"x {r.x:.2f} · y {r.y:.2f}<br>ground {r.ground_z:.2f} {U.ul} · DBH plane {r.bh_elevation:.2f} {U.ul}"
        + (f"<br>{r.message}" if r.status == STATUS_WARNING else "")
        for r in d.itertuples()
    ]
    _status_legend_traces(
        fig,
        d,
        "x",
        "y",
        sizes=lambda s: np.clip(np.nan_to_num(s.dbh * 40, nan=8), 8, 40),
        hover=lambda s: "%{text}<extra></extra>",
    )
    if truth:
        T = pd.DataFrame(truth)
        fig.add_trace(
            go.Scatter(
                x=U.L(T.x),
                y=U.L(T.y),
                mode="markers",
                name="true stem (demo)",
                marker=dict(
                    symbol="circle-open",
                    size=np.clip(T.dbh * 40, 8, 40),
                    color=SERIES_TRUTH,
                    line=dict(width=2),
                ),
                hovertemplate=f"true DBH %{{customdata:.1f}} {U.dl}<extra></extra>",
                customdata=U.D(T.dbh),
            )
        )
    fig.update_layout(
        height=560,
        margin=dict(l=10, r=10, t=30, b=10),
        legend=dict(orientation="h", y=1.06),
        xaxis_title=f"x ({U.ul})",
        yaxis_title=f"y ({U.ul})",
        hovermode="closest",
        clickmode="event+select",
    )
    fig.update_yaxes(scaleanchor="x", scaleratio=1)
    return fig


def plot_dbh_ci(df: pd.DataFrame, truth):
    d = df[~df.status.isin(NOT_MEASURED)].sort_values("dbh_d")
    d = d.assign(rank=np.arange(len(d)))
    fig = go.Figure()
    for status, style in STATUS_STYLE.items():
        sub = d[d.status == status]
        if sub.empty:
            continue
        fig.add_trace(
            go.Scatter(
                x=sub["rank"],
                y=sub.dbh_d,
                mode="markers",
                name=style["label"],
                marker=dict(color=style["color"], symbol=style["symbol"], size=9),
                error_y=dict(
                    type="data",
                    symmetric=False,
                    array=sub.ci_high_d - sub.dbh_d,
                    arrayminus=sub.dbh_d - sub.ci_low_d,
                    thickness=2,
                    width=4,
                    color=style["color"],
                ),
                customdata=np.c_[sub.tree_id, sub.ci_low_d, sub.ci_high_d],
                hovertemplate=f"Tree %{{customdata[0]}}<br>DBH %{{y:.2f}} {U.dl}<br>CI %{{customdata[1]:.2f}}–%{{customdata[2]:.2f}} {U.dl}<extra></extra>",
            )
        )
    if truth and "true_dbh_d" in d:
        fig.add_trace(
            go.Scatter(
                x=d["rank"],
                y=d.true_dbh_d,
                mode="markers",
                name="true DBH (demo)",
                marker=dict(symbol="line-ew-open", size=14, color=SERIES_TRUTH, line=dict(width=2)),
                hovertemplate=f"true %{{y:.2f}} {U.dl}<extra></extra>",
            )
        )
    fig.update_layout(
        height=360,
        margin=dict(l=10, r=10, t=30, b=10),
        legend=dict(orientation="h", y=1.1),
        xaxis_title="trees, sorted by DBH",
        yaxis_title=f"DBH ({U.dl})",
        hovermode="closest",
    )
    fig.update_xaxes(showticklabels=False)
    return fig


def plot_tree_slice(rec, fp: FitParams):
    pts = rec.points
    band = band_points(pts, fp)
    fig = go.Figure()
    if rec.fitted:
        theta = np.array(
            [rec.x, rec.y, rec.axis[0] / rec.axis[2], rec.axis[1] / rec.axis[2], rec.dbh / 2]
        )
        e = residuals(theta, band, fp.breast_height)
        inl = np.abs(e) < fp.inlier_tolerance
    else:
        inl = np.zeros(len(band), dtype=bool)
    for mask, name, color in (
        (inl, "inlier points", SERIES_ESTIMATE),
        (~inl, "outliers / clutter", "#9a9990"),
    ):
        if mask.any():
            fig.add_trace(
                go.Scattergl(
                    x=U.L(band[mask, 0]),
                    y=U.L(band[mask, 1]),
                    mode="markers",
                    name=name,
                    marker=dict(size=3, color=color, opacity=0.6),
                    hoverinfo="skip",
                )
            )
    if rec.fitted:
        t = np.linspace(0, 2 * np.pi, 200)
        for r, name, dash, width in (
            (rec.dbh / 2, f"DBH {U.D(rec.dbh):.2f} {U.dl}", "solid", 2),
            (rec.ci_low / 2, f"CI low {U.D(rec.ci_low):.2f}", "dash", 1.5),
            (rec.ci_high / 2, f"CI high {U.D(rec.ci_high):.2f}", "dash", 1.5),
        ):
            fig.add_trace(
                go.Scatter(
                    x=U.L(rec.x + r * np.cos(t)),
                    y=U.L(rec.y + r * np.sin(t)),
                    mode="lines",
                    name=name,
                    line=dict(color=STATUS_STYLE[rec.status]["color"], dash=dash, width=width),
                    hoverinfo="skip",
                )
            )
    fig.update_layout(
        height=420,
        margin=dict(l=10, r=10, t=30, b=10),
        legend=dict(orientation="h", y=1.12),
        xaxis_title=f"x ({U.ul})",
        yaxis_title=f"y ({U.ul})",
        title=dict(text=f"Breast-height band ({len(band)} points)", font=dict(size=13)),
    )
    fig.update_yaxes(scaleanchor="x", scaleratio=1)
    return fig


def plot_tree_3d(rec, fp: FitParams, max_points: int = 15000):
    pts = rec.points
    if len(pts) > max_points:
        pts = pts[np.random.default_rng(0).choice(len(pts), max_points, replace=False)]
    in_band = np.abs(pts[:, 2] - fp.breast_height) <= fp.band_half_width
    fig = go.Figure()
    fig.add_trace(
        go.Scatter3d(
            x=U.L(pts[~in_band, 0]),
            y=U.L(pts[~in_band, 1]),
            z=U.L(pts[~in_band, 2]),
            mode="markers",
            name="tree points",
            marker=dict(size=1.5, color="#9a9990"),
            hoverinfo="skip",
        )
    )
    fig.add_trace(
        go.Scatter3d(
            x=U.L(pts[in_band, 0]),
            y=U.L(pts[in_band, 1]),
            z=U.L(pts[in_band, 2]),
            mode="markers",
            name="DBH band",
            marker=dict(size=2, color=SERIES_ESTIMATE),
            hoverinfo="skip",
        )
    )
    if rec.fitted:
        t = np.linspace(0, 2 * np.pi, 60)
        ax = np.array(rec.axis)
        ref = np.array([1.0, 0, 0]) if abs(ax[0]) < 0.9 else np.array([0, 1.0, 0])
        u1 = np.cross(ax, ref)
        u1 /= np.linalg.norm(u1)
        u2 = np.cross(ax, u1)
        c0 = np.array([rec.x, rec.y, fp.breast_height])
        for h in (-fp.band_half_width, 0.0, fp.band_half_width):
            c = c0 + ax * (h / ax[2])
            ring = c[None] + rec.dbh / 2 * (np.cos(t)[:, None] * u1 + np.sin(t)[:, None] * u2)
            fig.add_trace(
                go.Scatter3d(
                    x=U.L(ring[:, 0]),
                    y=U.L(ring[:, 1]),
                    z=U.L(ring[:, 2]),
                    mode="lines",
                    showlegend=h == 0.0,
                    name="fitted cylinder",
                    line=dict(color=STATUS_STYLE[rec.status]["color"], width=5),
                    hoverinfo="skip",
                )
            )
    fig.update_layout(
        height=420,
        margin=dict(l=0, r=0, t=30, b=0),
        legend=dict(orientation="h", y=1.08),
        scene=dict(aspectmode="data", zaxis_title=f"height above ground ({U.ul})"),
    )
    return fig


def export_panel(records, fp: FitParams, seg: dict, source: str):
    st.subheader("Export")
    ctx = inv.context_for(
        source,
        fp,
        units=U.unit,
        crs=seg.get("crs"),
        crs_wkt=seg.get("crs_wkt"),
        ground=seg["gp"],
        segment=seg["sp"],
        excluded_by_reviewer=sorted(excluded_ids(seg)),
    )
    cols = st.columns(max(len(registry.exporters), 1))
    for col, (name, exp) in zip(cols, sorted(registry.exporters.items())):
        with col:
            st.markdown(f"**{exp.label or name}**")
            st.caption(exp.description)
            opts = {}
            for o in exp.options:
                key = f"exp_{name}_{o.name}"
                if o.choices:
                    opts[o.name] = st.selectbox(
                        o.name,
                        list(o.choices),
                        index=list(o.choices).index(o.default),
                        key=key,
                        help=o.help,
                    )
                elif isinstance(o.default, bool):
                    opts[o.name] = st.checkbox(o.name, o.default, key=key, help=o.help)
                elif isinstance(o.default, int):
                    opts[o.name] = int(
                        st.number_input(
                            o.name,
                            int(o.min if o.min is not None else -1e9),
                            int(o.max if o.max is not None else 1e9),
                            o.default,
                            key=key,
                            help=o.help,
                        )
                    )
                elif isinstance(o.default, float):
                    opts[o.name] = float(
                        st.number_input(
                            o.name,
                            float(o.min if o.min is not None else -1e9),
                            float(o.max if o.max is not None else 1e9),
                            o.default,
                            key=key,
                            help=o.help,
                        )
                    )
                else:
                    opts[o.name] = st.text_input(o.name, str(o.default), key=key, help=o.help)
            try:
                exp.resolve_options(opts)  # validate now so errors show immediately
            except Exception as exc:
                _fail(f"{name} export", exc)
                continue
            st.download_button(
                f"Download {exp.extension}",
                _deferred_export(exp, records, ctx, opts),  # built only when clicked
                file_name=f"trees.{opts['format']}"
                if "format" in opts
                else f"trees{exp.extension}",
                mime=exp.mime,
                key=f"dl_{name}",
                type="primary",
                width="stretch",
                on_click="ignore",
            )


def _deferred_export(exp, records, ctx, opts):
    """Callable for st.download_button: runs the exporter on click, in a worker thread."""

    def build() -> bytes:
        try:
            with tempfile.TemporaryDirectory() as td:
                out = exp.export(records, Path(td) / f"trees{exp.extension}", ctx, **opts)
                return out.read_bytes()
        except Exception:
            logger.exception(f"{exp.name} export failed")
            raise

    return build


def excluded_key(seg: dict) -> str:
    return f"excluded_{seg['run_id']}"


def excluded_ids(seg: dict) -> list[int]:
    """Tree ids the reviewer excluded in this session for this run."""
    return list(st.session_state.get(excluded_key(seg), []))


def reasons_key(seg: dict) -> str:
    return f"excluded_reasons_{seg['run_id']}"


def excluded_map(seg: dict) -> dict[int, str]:
    """{tree id: reason} of this session's exclusions for this run."""
    reasons = st.session_state.get(reasons_key(seg), {})
    return {t: reasons.get(t, "") for t in excluded_ids(seg)}


def _toggle_exclusion(seg: dict, tid: int) -> None:
    key = excluded_key(seg)
    cur = list(st.session_state.get(key, []))
    if tid in cur:
        st.session_state[key] = [t for t in cur if t != tid]
    else:
        st.session_state[key] = cur + [tid]
        reason = st.session_state.get(f"excl_reason_{tid}") or ""
        st.session_state.setdefault(reasons_key(seg), {})[tid] = reason


def added_key(seg: dict) -> str:
    return f"added_{seg['run_id']}"


def added_map(seg: dict) -> dict[int, str]:
    """{tree id: reason} of rejected clusters this session's reviewer kept as trees."""
    return dict(st.session_state.get(added_key(seg), {}))


def _toggle_addition(seg: dict, tid: int) -> None:
    cur = st.session_state.setdefault(added_key(seg), {})
    if tid in cur:
        cur.pop(tid)
    else:
        cur[tid] = st.session_state.get(f"add_reason_{tid}") or ""


def _load_exclusions(seg: dict, records) -> None:
    """Callback: apply a saved exclusions file to this run (matched by stem position)."""
    path = st.session_state.get("excl_file_sel")
    if not path:
        return
    try:
        matched, unmatched = excl.match(records, excl.load(Path(path)))
    except FIPError as exc:
        st.session_state["excl_load_msg"] = ("error", str(exc))
        return
    try:
        added, unmatched_add = excl.match(records, excl.load(Path(path)), action=excl.ADD)
    except FIPError:
        added, unmatched_add = {}, []
    unmatched = list(unmatched) + list(unmatched_add)
    key = excluded_key(seg)
    st.session_state[key] = sorted(set(st.session_state.get(key, [])) | set(matched))
    st.session_state.setdefault(reasons_key(seg), {}).update(matched)
    st.session_state.setdefault(added_key(seg), {}).update(added)
    msg = f"Applied {len(matched)} saved exclusion(s) and {len(added)} addition(s) from `{Path(path).name}`."
    if unmatched:
        msg += f" {len(unmatched)} matched no tree in this run (see the Log tab)."
    st.session_state["excl_load_msg"] = ("warning" if unmatched else "success", msg)


def exclusion_panel(records, seg: dict) -> None:
    """Reviewer's list of trees to leave out (shrubs, structures the checks let through)."""
    choices = [r.tree_id for r in records if r.status not in (STATUS_FAILED, STATUS_ADDED)]
    by_id = {r.tree_id: r for r in records}
    with st.expander("📂 Reuse a saved review (exclusions.json)", expanded=False):
        st.caption(
            "Saving results writes `exclusions.json` next to them. Load it here (or one from an "
            "earlier run with other settings) to exclude the same trees again: they are matched "
            f"by stem position, within {excl.MATCH_TOLERANCE * 100:.0f} cm."
        )
        browse("excl_file", mode="file", extensions={".json"}, pref_key="last_exclusions_dir")
        st.button(
            "Apply saved exclusions",
            on_click=_load_exclusions,
            args=(seg, records),
            disabled=not st.session_state.get("excl_file_sel"),
        )
        msg = st.session_state.pop("excl_load_msg", None)
        if msg:
            getattr(st, msg[0])(msg[1])
        current = excl.excluded_in(records)
        if current:
            import json

            st.download_button(
                f"Download exclusions.json ({len(current)} decisions)",
                json.dumps(
                    {
                        "format": excl.FORMAT,
                        "version": excl.VERSION,
                        "source": seg.get("source", ""),
                        "units": "m",
                        "trees": [e.to_dict() for e in current],
                    },
                    indent=2,
                ),
                file_name=excl.FILE_NAME,
                mime="application/json",
            )
    st.multiselect(
        "Exclude from the results (reviewer)",
        choices,
        key=excluded_key(seg),
        format_func=lambda t: f"T{t} · {U.D(by_id[t].dbh):.0f} {U.dl}" if t in by_id else f"T{t}",
        help="Shrubs, structures or anything else you don't want counted. Excluded trees stay in "
        "the CSV with status 'excluded', are left out of totals, maps, DXF and GeoJSON, and are "
        "listed in run.json. Tip: click a tree on the map, then use 'Exclude this tree' in Tree detail.",
    )


def save_panel(records, fp: FitParams, seg: dict) -> None:
    """Write every export plus run.json to a folder on disk (the installed-app workflow)."""
    with st.expander("💾 Save results to a folder", expanded=False):
        src = seg.get("input_path") or ""
        default_name = (
            Path(src).stem if src and Path(src).is_file() else Path(src).name if src else "demo"
        ) + "_inventory"
        if src and "output_dir" not in st.session_state:
            # start the output chooser next to the input file
            parent = Path(src).parent if Path(src).is_file() else Path(src)
            st.session_state["output_dir"] = str(parent)
            st.session_state["output_typed"] = str(parent)
            st.session_state["output_sel"] = str(parent)
        c1, c2 = st.columns([3, 2])
        with c1:
            folder = browse("output", mode="dir", pref_key="last_output_dir")
        with c2:
            name = st.text_input(
                "New subfolder for this run", default_name, help="Created inside the chosen folder."
            )
            formats = st.multiselect(
                "Formats",
                sorted(registry.exporters),
                default=[f for f in ("csv", "dxf", "geojson", "points") if f in registry.exporters],
                format_func=lambda n: registry.exporters[n].label or n,
            )
            go = st.button(
                "Save results", type="primary", disabled=not (folder and formats), width="stretch"
            )
        if go:
            out = Path(folder) / name.strip() if name.strip() else Path(folder)
            ctx = inv.context_for(
                seg.get("source", ""),
                fp,
                units=U.unit,
                crs=seg.get("crs"),
                crs_wkt=seg.get("crs_wkt"),
                ground=seg["gp"],
                segment=seg["sp"],
                excluded_by_reviewer=sorted(excluded_ids(seg)),
            )
            try:
                with st.spinner(f"writing to {out} …"):
                    written = inv.export_records(records, out, formats, ctx)
                save_pref("last_output_dir", str(folder))
                st.success(f"Saved {len(written)} files to `{out}`")
                st.code("\n".join(p.name for p in written), language=None)
                logger.info(f"app: saved {len(written)} files to {out}")
            except Exception as exc:
                _fail("Saving results", exc)


def settings_panel(
    gp: inv.GroundParams, sp: inv.SegmentParams, fp: FitParams, seg: dict | None
) -> None:
    """Show every setting of the current run and save them as a config file for `fip -c`."""
    import yaml
    from dataclasses import asdict

    st.subheader("Settings")
    st.caption(
        "Everything that controls the extraction. Ground and segmentation come from **2 · Find trees** "
        "(applied when you press *Run tree extraction*); the fit settings from **3 · Fit stems** apply "
        "immediately. Lengths are in metres. The file works with the command line: "
        "`fip inventory INPUT -c inventory.yaml`."
    )
    used_g, used_s = (seg["gp"], seg["sp"]) if seg else (gp, sp)
    if seg and (asdict(used_g) != asdict(gp) or asdict(used_s) != asdict(sp)):
        st.warning(
            "Ground or segmentation settings changed since the last run; press **Run tree extraction** to apply them."
        )
    cfg = {"ground": asdict(gp), "segment": asdict(sp), "fit": fp.to_dict()}
    profile = st.session_state.get("profile", site_profiles.DEFAULT)
    text = (
        f"# LiDAR Tree Inventory settings (metres); started from site profile: {profile}\n"
        + yaml.safe_dump(cfg, sort_keys=False)
    )
    st.code(text, language="yaml")
    c1, c2 = st.columns(2)
    c1.download_button(
        "Download inventory.yaml",
        text,
        file_name="inventory.yaml",
        mime="text/yaml",
        width="stretch",
    )
    folder = st.session_state.get("output_sel") or load_prefs().get("last_output_dir")
    if folder and c2.button(f"Save to {folder}", width="stretch"):
        try:
            target = Path(folder) / "inventory.yaml"
            target.write_text(text, encoding="utf-8")
            st.success(f"Saved `{target}`")
        except OSError as exc:
            _fail("Saving settings", exc)
    profile_save_panel(gp, sp, fp)


def calibration_panel(records, fp: FitParams):
    st.subheader("Calibrate the systematic uncertainty")
    st.markdown(
        "Upload field measurements (CSV with columns **x, y, dbh** in the same coordinate frame). "
        "Residuals not explained by each tree's statistical error become the *systematic uncertainty* — "
        "the CI then reaches its nominal coverage on data like yours."
    )
    c1, c2 = st.columns(2)
    f = c1.file_uploader("Reference CSV", type=["csv"], key="calib_csv")
    unit = c2.selectbox("Reference DBH unit", ["auto", "cm", "m"])
    maxd = c2.slider("Max position mismatch (m)", 0.1, 3.0, 0.5, 0.1)
    if f is None:
        return
    try:
        ref_df = pd.read_csv(io.BytesIO(f.getvalue()))
        ref_df.columns = [c.strip().lower() for c in ref_df.columns]
        missing = [c for c in ("x", "y", "dbh") if c not in ref_df]
        if missing:
            st.error(f"Reference CSV is missing column(s) {missing}; found {list(ref_df.columns)}")
            return
        ref = _to_metres(ref_df[["x", "y", "dbh"]].to_numpy(float), unit)
        res = calibrate(records, ref, fp.model_sd, maxd, current_dbh_offset=fp.dbh_offset)
    except Exception as exc:
        _fail("calibration", exc)
        return
    m = st.columns(4)
    m[0].metric("Matched", f"{res.n_matched} / {res.n_reference}")
    m[1].metric("Bias", f"{res.bias * 100:+.2f} cm")
    m[2].metric("RMSE", f"{res.rmse * 100:.2f} cm")
    m[3].metric("Current CI coverage", f"{res.coverage:.0%}", help=f"target {fp.confidence:.0%}")
    st.info(
        f"Suggested systematic uncertainty: **{res.model_sd * 100:.2f} cm** (currently {fp.model_sd * 100:.2f} cm)."
    )
    if st.button("Apply suggested value", type="primary"):
        st.session_state["model_sd_cm"] = round(min(res.model_sd * 100, 5.0), 2)
        st.rerun()

    st.subheader("DBH offset")
    if res.bias_grows_with_dbh:
        st.warning(
            f"The error grows with tree size ({res.bias_per_10cm * 100:+.2f} cm per 10 cm of DBH). "
            "A constant offset would over-correct small trees and under-correct big ones: check "
            "the breast height, the ground and the units first."
        )
    elif not res.bias_significant:
        st.info(
            f"The bias ({res.bias * 100:+.2f} cm) is within the noise (± {2 * res.bias_se * 100:.2f} "
            "cm): no DBH offset needed."
        )
    else:
        st.info(
            f"Scanned DBH is on average {res.bias * 100:+.2f} cm (± {res.bias_se * 100:.2f}) off the "
            f"tape. Suggested DBH offset: **{res.suggested_dbh_offset * 100:+.1f} cm** (currently "
            f"{fp.dbh_offset * 100:+.1f} cm)."
            + (" The full correction is beyond the ± 2 cm limit: check the breast height, the "
               "ground and the units first." if res.offset_capped else "")
        )
        if st.button("Apply suggested DBH offset", type="primary"):
            st.session_state["dbh_offset_d"] = round(res.suggested_dbh_offset * 100, 1)
            st.rerun()


def log_panel():
    st.caption(f"Log file: `{LOG_FILE}`")
    try:
        lines = LOG_FILE.read_text(encoding="utf-8", errors="replace").splitlines()[-300:]
    except FileNotFoundError:
        lines = ["(no log yet)"]
    level = st.segmented_control("Show", ["all", "warnings+", "errors"], default="all") or "all"
    if level == "warnings+":
        lines = [ln for ln in lines if "WARNING" in ln or "ERROR" in ln]
    elif level == "errors":
        lines = [ln for ln in lines if "ERROR" in ln]
    st.code("\n".join(lines[-200:]) or "(nothing at this level)", language="log")
    if registry.load_errors:
        st.warning(
            "Plugins that failed to load:\n\n"
            + "\n".join(f"- `{k}`: {v}" for k, v in registry.load_errors.items())
        )


# --------------------------------------------------------------------------- main


def main():
    icon = Path(__file__).with_name("icon.png")
    st.set_page_config(
        page_title="LiDAR Tree Inventory",
        page_icon=str(icon) if icon.exists() else "🌲",
        layout="wide",
    )
    _init()
    st.title("🌲 LiDAR tree inventory")
    st.markdown(
        f"<div style='text-align:center; opacity:0.7; margin-top:-0.8rem'>"
        f"Version {escape(app_version())}</div>",
        unsafe_allow_html=True,
    )
    st.caption(
        "Segment point clouds for stem inventory or airborne canopy screening. Airborne mode "
        "can also attempt stem fits when lower trunk returns are present."
    )

    global U
    kind, key, path, upload, demo, reader_opts, cloud_units = sidebar_source()
    U = sidebar_units(cloud_units)
    sidebar_profile(U)
    run_btn, gp, sp, mode, auto_tile, tile_size, tile_overlap, include_stems = sidebar_segmentation()
    fp = sidebar_fit(mode)

    if fp is not None:
        fit_seg = inv.SegmentParams() if mode == "airborne_screen" else sp
        for issue in inv.check_band_inside_slice(fp, fit_seg):
            st.sidebar.warning(issue)
    drive_panel(
        U,
        {"ground": asdict(gp), "segment": asdict(sp), "fit": fp.to_dict()} if fp is not None else None,
    )

    ready = (
        kind == "demo"
        or (kind == "path" and path and Path(path).expanduser().exists())
        or (kind == "upload" and upload)
    )
    seg = st.session_state.get("seg")
    stale = seg is not None and seg.get("source_key") != key
    if run_btn:
        if not ready:
            st.sidebar.error("Choose a point cloud first.")
        else:
            progress = st.progress(0.0, "loading point cloud…")
            try:
                manual_crop = st.session_state.get("crop", "") if kind != "demo" else ""
                use_auto_tiles = auto_tile and kind == "path" and not manual_crop
                if use_auto_tiles:
                    inputs = inv.expand_inputs(path)
                    use_auto_tiles = bool(inputs) and all(
                        p.suffix.lower() in (".las", ".laz") for p in inputs
                    )
                if use_auto_tiles:
                    if mode == "airborne_screen":
                        class CanopyProgress:
                            def progress(self, fraction, text):
                                progress.progress(float(fraction) * (0.5 if include_stems else 1.0), text)

                        seg = run_tiled_canopy_screen(
                            inputs, gp, sp, CanopyProgress(), units=cloud_units,
                            tile_size=tile_size, overlap=tile_overlap,
                            reader_options=reader_opts,
                        )
                        if include_stems and fp is not None:
                            try:
                                peak_centers = canopy_peak_centers(seg.get("trees", {}))
                                stem = run_tiled_stem_inventory(
                                    inputs, gp, inv.SegmentParams(), fp, progress,
                                    units=cloud_units, tile_size=tile_size, overlap=tile_overlap,
                                    reader_options=reader_opts, progress_offset=0.5,
                                    progress_scale=0.5, center_hints=peak_centers,
                                )
                                seg["stem_records"] = stem["tiled_records"]
                                seg["stem_tile_summaries"] = stem["tile_summaries"]
                                seg["stem_fit"] = stem["run_fit"]
                                seg["stem_sp"] = stem["sp"]
                                seg["stem_error"] = ""
                                seg["seconds"] += stem["seconds"]
                            except Exception as exc:
                                seg["stem_records"] = []
                                seg["stem_error"] = str(exc)
                                logger.exception(f"airborne stem pass failed: {exc}")
                    else:
                        seg = run_tiled_stem_inventory(
                            inputs, gp, sp, fp, progress, units=cloud_units,
                            tile_size=tile_size, overlap=tile_overlap,
                            reader_options=reader_opts,
                        )
                    truth = None
                    cloud = None
                    source_text = "; ".join(seg["sources"])
                    n_points = seg["n_points"]
                else:
                    cloud, truth = load_source(
                        kind,
                        key,
                        path,
                        tuple(sorted(reader_opts.items())),
                        demo,
                        upload,
                        cloud_units,
                        manual_crop,
                    )
                    seg = run_segmentation(cloud, gp, sp, progress, mode)
                    if mode == "airborne_screen" and include_stems and fp is not None:
                        try:
                            progress.progress(0.5, "stem segmentation and DBH fitting…")
                            peak_centers = canopy_peak_centers(seg.get("trees", {}))
                            seg["stem_records"] = run_stem_inventory_cloud(
                                cloud, gp, fp, center_hints=peak_centers
                            )
                            seg["stem_fit"] = asdict(fp)
                            seg["stem_sp"] = inv.SegmentParams()
                            seg["stem_error"] = ""
                        except Exception as exc:
                            seg["stem_records"] = []
                            seg["stem_error"] = str(exc)
                    source_text = "; ".join(cloud.sources)
                    n_points = len(cloud.xyz)
                seg.update(
                    source_key=key,
                    mode=mode,
                    truth=truth,
                    source=source_text,
                    n_points=n_points,
                    input_path=path if kind == "path" else "",
                    auto_tiled=bool(use_auto_tiles),
                    tile_size=tile_size,
                    tile_overlap=tile_overlap,
                )
                st.session_state["seg"] = seg
                stale = False
                logger.info(
                    f"segmentation run {seg['run_id']}: "
                    f"{len(seg.get('trees', {})) or len(seg.get('tiled_records', []))} candidates "
                    f"in {seg['seconds']:.1f}s"
                )
            except Exception as exc:
                progress.empty()
                _fail("Segmentation", exc)
                return
            progress.empty()
            if cloud_units == "auto" and seg.get("units", "m") != U.unit:
                st.rerun()  # units came from the file header: redraw the sidebar in those units

    if seg is None:
        st.info(
            "Pick a point cloud in the sidebar and press **Run tree extraction**. "
            "The demo plot is a quick way to see the whole workflow, with known true DBH values."
        )
        return
    if stale:
        st.warning(
            "The source changed since the last run; results below are for the previous source. Press **Run tree extraction** to update."
        )
    saved_fit = seg.get("stem_fit") or seg.get("run_fit")
    if fp is not None and saved_fit:
        if asdict(fp) != saved_fit:
            st.warning(
                "The displayed stem results use the fit settings saved when extraction ran. "
                "Press **Run tree extraction** to apply the changed stem settings."
            )
        fp = FitParams(**saved_fit)
    if seg.get("mode") == "airborne_screen":
        if seg.get("auto_tiled"):
            st.info(
                f"Automatically screened and merged {seg.get('tile_count', 0)} overlapping tiles "
                f"({seg.get('skipped_tiles', 0)} empty tiles skipped). "
                "Candidates are assigned by their XY center and near-identical results within "
                "1.5 m across tile seams are merged."
            )
        canopy_screen_panel(seg)
        stem_results_panel(seg)
        airborne_results_save_panel(seg, seg["gp"], seg["sp"], fp or FitParams())
        if not seg.get("auto_tiled"):
            st.info(
                "For tuning, start with a small representative crop containing a few known trees. "
                "Compare canopy locations and DBH coverage with field measurements, save that run "
                "bundle, then use the recorded settings for the full dataset."
            )
        return
    if fp is None:
        return

    if seg.get("tiled_records"):
        fitted_tiled = sum(r.fitted for r in seg["tiled_records"])
        band_supported = sum(r.n_band_points >= fp.min_band_points for r in seg["tiled_records"])
        with st.expander("Breast-height return precheck", expanded=band_supported == 0):
            m1, m2 = st.columns(2)
            m1.metric("Stem candidates with fit records", f"{len(seg['tiled_records']):,}")
            m2.metric("Candidates with enough breast-height returns", f"{band_supported:,}")
            st.caption(
                f"Band: {fp.breast_height - fp.band_half_width:.2f}–"
                f"{fp.breast_height + fp.band_half_width:.2f} m above ground; "
                f"{fitted_tiled:,} DBH fits passed the checks."
            )
    else:
        precheck = stem_support_precheck(seg["trees"], fp)
        with st.expander("Breast-height return precheck", expanded=precheck["band_candidates"] == 0):
            m1, m2, m3 = st.columns(3)
            m1.metric("Points in DBH band", f"{precheck['band_points']:,}")
            m2.metric(
                "Candidates with enough band points",
                f"{precheck['band_candidates']:,} / {precheck['candidates']:,}",
            )
            m3.metric("Also reaching above breast height", f"{precheck['rising_candidates']:,}")
            st.caption(
                f"The band is {fp.breast_height - fp.band_half_width:.2f}–"
                f"{fp.breast_height + fp.band_half_width:.2f} m above ground. This checks point "
                "availability only; it does not prove that points form real trunk surfaces."
            )
            if precheck["band_candidates"] == 0:
                st.error(
                    "No candidate has enough returns in the DBH band. These data cannot support "
                    "reliable DBH fits with the current breast height and band width."
                )
            elif precheck["band_candidates"] < max(3, 0.1 * precheck["candidates"]):
                st.warning(
                    "Only a small share of candidates has enough breast-height returns. Inspect "
                    "the point cloud at that height before relaxing the trunk checks."
                )

    with st.spinner("fitting stems…"):
        try:
            records = (
                seg["tiled_records"] if seg.get("tiled_records")
                else fit_all(seg["run_id"], asdict(fp), seg)
            )
            baseline_ids = None
            if not seg.get("tiled_records") and fp.reject_non_stems and abs(fp.min_stem_continuity - 0.8) > 1e-9:
                baseline_fit = asdict(fp)
                baseline_fit["min_stem_continuity"] = 0.8
                baseline_records = fit_all(seg["run_id"], baseline_fit, seg)
                baseline_ids = {r.tree_id for r in baseline_records if r.fitted}
        except Exception as exc:
            _fail("Fitting", exc)
            return
    if baseline_ids is not None:
        selected_ids = {r.tree_id for r in records if r.fitted}
        gained = len(selected_ids - baseline_ids)
        lost = len(baseline_ids - selected_ids)
        st.info(
            f"Continuity sensitivity vs the 80% default: {gained - lost:+d} net fitted "
            f"candidates ({gained} newly passed, {lost} no longer passed). "
            "Review changed candidates on the map before exporting."
        )
    records = inv.apply_additions(inv.apply_exclusions(records, excluded_map(seg)), added_map(seg))
    df = to_display(match_truth(records_frame(records), seg.get("truth")))
    if df.empty:
        st.warning("No trees to show.")
        return
    all_failed = bool(records) and not any(r.fitted for r in records)
    if all_failed:
        why = inv.rejection_summary(records)
        reasons = {row["reason"] for row in why}
        if reasons & {
            "too little of the cluster on the trunk",
            "trunk not continuous",
            "lean beyond the limit",
            "too few points at breast height",
        }:
            st.error(
                "No stems could be measured, so this run has no DBH results. The candidates "
                "do not contain enough continuous, near-vertical trunk surface at breast "
                "height. This commonly happens with airborne canopy LiDAR, which records "
                "crowns and ground but few trunk returns. Inspect a height-normalized slice "
                "from about 1–3 m above ground. For a stem inventory, use ground-based "
                "mobile or terrestrial LiDAR with visible trunk returns. Do not loosen the "
                "trunk checks unless that slice visibly contains stems; doing so can turn "
                "shrubs and clutter into false DBH measurements."
            )
        else:
            st.error(
                "No stems could be measured, so this run has no DBH results. Review the "
                "rejection reasons below and inspect several candidate point clusters before "
                "changing fitting limits."
            )
    summary_row(df, seg["extent"], seg.get("truth"))
    rejection_panel(records)

    save_panel(records, fp, seg)
    tab_map, tab_tree, tab_table, tab_cal, tab_set, tab_log = st.tabs(
        ["Map", "Tree detail", "Table & export", "Calibration", "Settings", "Log"]
    )
    with tab_map:
        n_rejected = sum(r.status == STATUS_FAILED for r in records)
        if n_rejected:
            st.caption(
                f"Showing {n_rejected:,} rejected candidates as red X markers. Hover for the "
                "rejection reason; select one to inspect its points in Tree detail."
            )
        event = st.plotly_chart(
            plot_map(df, seg.get("truth")),
            width="stretch",
            on_select="rerun",
            key="map",
            theme="streamlit",
        )
        try:
            picked = event.selection.points
            if picked and picked[0].get("customdata") is not None:
                st.session_state["tree_pick"] = int(picked[0]["customdata"][0])
                st.caption(
                    f"Selected tree {st.session_state['tree_pick']} — see the Tree detail tab."
                )
        except (AttributeError, KeyError, IndexError, TypeError):
            pass
        georef_panel(records, seg, U)
        st.plotly_chart(plot_dbh_ci(df, seg.get("truth")), width="stretch", theme="streamlit")
        st.caption(
            f"Bars are {fp.confidence:.0%} confidence intervals ({fp.ci_method}). "
            f"Segmentation: {seg['n_points']:,} processed points, "
            f"{len(seg.get('tiled_records', [])) or len(seg.get('trees', {}))} candidates, "
            f"{seg['seconds']:.1f} s. "
            f"Input units: {LABELS[seg.get('units', 'm')]}; CRS: {seg.get('crs') or 'unknown'}; "
            f"ground: {'file classification' if seg.get('classified') and seg['gp'].source != 'csf' else 'CSF'}."
        )

    with tab_tree:
        ids = df.tree_id.tolist()
        default = st.session_state.get("tree_pick", ids[0])
        tid = st.selectbox(
            "Tree",
            ids,
            index=ids.index(default) if default in ids else 0,
            format_func=lambda i: (
                f"{i} · {STATUS_STYLE[df.set_index('tree_id').status[i]]['label']}"
            ),
        )
        rec = next(r for r in records if r.tree_id == tid)
        if rec.status in (STATUS_FAILED, STATUS_ADDED):
            is_added = rec.status == STATUS_ADDED
            b1, b2 = st.columns([2, 3])
            if not is_added:
                b2.selectbox(
                    "Reason",
                    excl.ADD_REASONS,
                    index=None,
                    key=f"add_reason_{tid}",
                    placeholder="Reason (optional)",
                    label_visibility="collapsed",
                )
            b1.button(
                "Not a tree after all" if is_added else "✚ This is a tree",
                key=f"toggle_add_{tid}",
                on_click=_toggle_addition,
                args=(seg, tid),
                help="Keep this rejected object as a tree: its position goes to the map, CSV, "
                "GeoJSON, GPX and DXF (as a cross), without a DBH. Saved with the results in "
                "exclusions.json and reapplied by position on later runs.",
            )
        else:
            is_excl = tid in excluded_ids(seg)
            b1, b2 = st.columns([2, 3])
            if not is_excl:
                b2.selectbox(
                    "Reason",
                    excl.REASONS,
                    index=None,
                    key=f"excl_reason_{tid}",
                    placeholder="Reason (optional)",
                    label_visibility="collapsed",
                )
            b1.button(
                "Include this tree again" if is_excl else "Exclude this tree",
                key=f"toggle_excl_{tid}",
                on_click=_toggle_exclusion,
                args=(seg, tid),
                help="Leave this tree out of the results (e.g. a shrub or a structure). "
                "Saved with the results in exclusions.json.",
            )
        if rec.fitted:
            st.markdown(
                f"**DBH {U.D(rec.dbh):.2f} {U.dl}**, {rec.confidence:.0%} CI "
                f"[{U.D(rec.ci_low):.2f}, {U.D(rec.ci_high):.2f}] {U.dl} · tilt {rec.tilt_deg:.1f}° · "
                f"arc coverage {rec.arc_coverage:.0%} · inliers {rec.inlier_ratio:.0%} · RMSE {rec.rmse * 1000:.1f} mm"
            )
            st.markdown(
                f"Ground {U.L(rec.ground_z):.3f} {U.ul} · DBH plane elevation "
                f"**{U.L(rec.bh_elevation):.3f} {U.ul}** · lengths in {LABELS[U.unit]}"
            )
        if rec.message:
            (st.error if rec.status == STATUS_FAILED else st.warning)(rec.message)
        c1, c2 = st.columns(2)
        c1.plotly_chart(plot_tree_slice(rec, fp), width="stretch", theme="streamlit")
        c2.plotly_chart(plot_tree_3d(rec, fp), width="stretch", theme="streamlit")

    with tab_table:
        exclusion_panel(records, seg)
        status_filter = st.multiselect(
            "Status",
            list(STATUS_STYLE),
            default=list(STATUS_STYLE),
            format_func=lambda s: STATUS_STYLE[s]["label"],
        )
        shown = df[df.status.isin(status_filter)]
        cols = [
            "tree_id",
            "status",
            "dbh_d",
            "ci_low_d",
            "ci_high_d",
            "dbh_se_d",
            "x",
            "y",
            "ground_z",
            "bh_elevation",
            "arc_coverage",
            "inlier_ratio",
            "tilt_deg",
            "n_band_points",
            "dbh_method",
            "message",
        ]
        cols += [c for c in df.columns if c.startswith("basal_area")] + [
            c for c in ("true_dbh_d", "covered") if c in df
        ]
        st.dataframe(
            shown[cols],
            hide_index=True,
            width="stretch",
            column_config={
                "dbh_d": st.column_config.NumberColumn(f"DBH ({U.dl})", format="%.2f"),
                "ci_low_d": st.column_config.NumberColumn("CI low", format="%.2f"),
                "ci_high_d": st.column_config.NumberColumn("CI high", format="%.2f"),
                "dbh_se_d": st.column_config.NumberColumn(f"SE ({U.dl})", format="%.3f"),
                "arc_coverage": st.column_config.ProgressColumn(
                    "Arc coverage", min_value=0, max_value=1, format="percent"
                ),
                "inlier_ratio": st.column_config.ProgressColumn(
                    "Inliers", min_value=0, max_value=1, format="percent"
                ),
                "bh_elevation": st.column_config.NumberColumn(
                    f"DBH elevation ({U.ul})", format="%.3f"
                ),
                "ground_z": st.column_config.NumberColumn(f"Ground ({U.ul})", format="%.3f"),
                "x": st.column_config.NumberColumn(f"x ({U.ul})", format="%.3f"),
                "y": st.column_config.NumberColumn(f"y ({U.ul})", format="%.3f"),
            },
        )
        export_panel(records, fp, seg, seg.get("source", ""))

    with tab_cal:
        calibration_panel(records, fp)
    with tab_set:
        settings_panel(gp, sp, fp, seg)
    with tab_log:
        log_panel()


main()
