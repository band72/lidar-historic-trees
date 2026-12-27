"""The slow stages behind "Run tree extraction": loading, segmentation, tiled runs, fits."""

from __future__ import annotations

import hashlib
import tempfile
import time
from dataclasses import asdict
from pathlib import Path

import numpy as np
import streamlit as st

from forest_inventory_pipeline import inventory as inv
from forest_inventory_pipeline.synthetic import make_plot
from forest_inventory_pipeline.traits.dbh.robust_fit import FitParams
from forest_inventory_pipeline.utils import logger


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
    meta = tiling.input_metadata(inputs) or {}
    candidates: list[tuple[str, np.ndarray]] = []
    total_points = 0
    skipped = 0
    classified = False
    logger.info(
        f"airborne canopy auto-tiling: {len(tiles)} tiles, {tile_size:g} m cores, "
        f"{overlap:g} m overlap"
    )
    spill = tiling.partition_las(
        inputs, tiles, source_units, units=units,
        chunk_size=int((reader_options or {}).get("chunk_size", tiling.DEFAULT_CHUNK)),
    )
    try:
        for index, tile in enumerate(tiles, start=1):
            progress.progress((index - 1) / len(tiles), f"reading canopy tile {index}/{len(tiles)}…")
            try:
                cloud = spill.load(tile)
                spill.release(tile)  # the points are in memory now; free the disk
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
    finally:
        spill.close()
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


def extract(
    kind: str, key: str, path: str, upload, demo, reader_opts: dict, cloud_units: str,
    gp: inv.GroundParams, sp: inv.SegmentParams, fp: FitParams | None, progress,
    *, mode: str, auto_tile: bool, tile_size: float, tile_overlap: float, include_stems: bool,
) -> dict:
    """Load the source and find its trees (and, in airborne mode, its stems): one run's results."""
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
                logger.exception(f"airborne stem pass failed: {exc}")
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
    return seg
