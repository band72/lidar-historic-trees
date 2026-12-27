"""
Processing a point cloud too large for memory as a grid of overlapping square tiles.

Each tile is a *core* cell of ``size`` m plus an *overlap* buffer on every side. The stages
(ground, heights, segmentation, fit) run on the buffered tile; a tree is kept only by the
tile whose core contains its stem centre. Cores are half-open, ``[xmin, xmax) x [ymin, ymax)``,
and the outer tiles also own everything beyond their outer edges (a stem centre can be fitted
just outside the points' extent), so every location has exactly one owner: trees are neither
lost nor doubled at tile edges.

LAS/LAZ inputs are read once: :func:`partition_las` streams the points into one spill file per
buffered tile, and each tile is then loaded from its own file (memory: one buffered tile).
"""

from __future__ import annotations

import errno
import math
import os
import re
import shutil
import tempfile
import time
from dataclasses import dataclass
from pathlib import Path

import numpy as np

from .errors import ParameterError

MIN_SIZE = 20.0
MIN_OVERLAP = 5.0
DEFAULT_OVERLAP = 10.0

Box = tuple[float, float, float, float]  # xmin, ymin, xmax, ymax (m)


@dataclass(frozen=True)
class Tile:
    row: int
    col: int
    core: Box
    buffered: Box
    last_row: bool
    last_col: bool

    @property
    def name(self) -> str:
        return f"r{self.row}c{self.col}"

    def owns(self, x: float, y: float) -> bool:
        """Whether a stem at (x, y) belongs to this tile (each location has one owner)."""
        x0, y0, x1, y1 = self.core
        in_x = (self.col == 0 or x >= x0) and (self.last_col or x < x1)
        in_y = (self.row == 0 or y >= y0) and (self.last_row or y < y1)
        return in_x and in_y


def plan_tiles(extent: Box, size: float, overlap: float = DEFAULT_OVERLAP) -> list[Tile]:
    """
    Square tiles of ``size`` m covering ``extent``, aligned to its minimum corner, row-major
    (rows along y). Each is processed over its core grown by ``overlap`` m on every side.

    :raises ParameterError: size < 20 m, overlap < 5 m, or overlap >= size / 2.
    """
    if size < MIN_SIZE:
        raise ParameterError(f"tile size must be at least {MIN_SIZE:.0f} m, got {size:g} m")
    if overlap < MIN_OVERLAP:
        raise ParameterError(f"tile overlap must be at least {MIN_OVERLAP:.0f} m, got {overlap:g} m")
    if overlap >= size / 2:
        raise ParameterError(
            f"tile overlap ({overlap:g} m) must be less than half the tile size ({size:g} m)"
        )
    xmin, ymin, xmax, ymax = (float(v) for v in extent)
    ncol = max(1, math.ceil((xmax - xmin) / size))
    nrow = max(1, math.ceil((ymax - ymin) / size))
    tiles = []
    for r in range(nrow):
        for c in range(ncol):
            x0, y0 = xmin + c * size, ymin + r * size
            core = (x0, y0, x0 + size, y0 + size)
            buffered = (x0 - overlap, y0 - overlap, x0 + size + overlap, y0 + size + overlap)
            tiles.append(Tile(r, c, core, buffered, r == nrow - 1, c == ncol - 1))
    return tiles


# --- extent and crop boxes ---------------------------------------------------------------------


def cloud_extent(paths, units: str = "auto") -> tuple[Box, str] | None:
    """
    The XY extent of the input file(s) in metres and their unit, from LAS/LAZ headers only
    (no points are read). None when any input is not LAS/LAZ: those formats have no cheap
    extent and are loaded once, then sliced.

    Units follow ``load_cloud``: an explicit ``units`` beats the header; files that declare
    different units, or some declaring and some not, are refused.
    """
    from .crs import from_las_header
    from .errors import InputDataError
    from .inventory import expand_inputs
    from .units import normalize_unit, to_metres

    files = expand_inputs(paths)
    if not files or any(p.suffix.lower() not in (".las", ".laz") for p in files):
        return None
    import laspy

    mins, maxs, declared = [], [], set()
    for p in files:
        try:
            with laspy.open(str(p)) as fh:
                h = fh.header
                mins.append(h.mins[:2])
                maxs.append(h.maxs[:2])
                declared.add(from_las_header(h).units)
        except Exception as exc:
            raise InputDataError(f"{p.name}: cannot read the LAS/LAZ header: {exc}") from exc
    if units not in (None, "", "auto"):
        unit = normalize_unit(units)
    else:
        if len(declared) > 1:
            raise InputDataError(
                f"input files declare different units ({sorted(str(u) for u in declared)}); "
                "process them separately or set the units explicitly (--units)"
            )
        unit = declared.pop() or "m"
    lo, hi = [min(m[i] for m in mins) for i in (0, 1)], [max(m[i] for m in maxs) for i in (0, 1)]
    ext = tuple(float(to_metres(v, unit)) for v in (lo[0], lo[1], hi[0], hi[1]))
    return ext, unit  # type: ignore[return-value]


def input_metadata(paths) -> dict | None:
    """
    CRS, CRS WKT and source names of LAS/LAZ input(s), from the first header (no points are
    read); None for other formats. Units come from ``cloud_extent``.
    """
    from .crs import from_las_header
    from .inventory import expand_inputs

    files = expand_inputs(paths)
    if not files or any(p.suffix.lower() not in (".las", ".laz") for p in files):
        return None
    import laspy

    with laspy.open(str(files[0])) as fh:
        info = from_las_header(fh.header)
    return dict(crs=info.crs, crs_wkt=info.wkt, sources=[str(p) for p in files])


def crop_box(tile: Tile, unit: str) -> str:
    """The tile's buffered box as ``xmin,ymin,xmax,ymax`` in ``unit``, for ``load_cloud(crop=)``."""
    from .units import from_metres

    return ",".join(f"{float(from_metres(v, unit)):.4f}" for v in tile.buffered)


# --- single-pass partition of LAS/LAZ into per-tile spill files ------------------------------

#: one spilled point: coordinates in the file's units, and the ASPRS class
_SPILL = np.dtype([("x", "<f8"), ("y", "<f8"), ("z", "<f8"), ("c", "u1")])
DEFAULT_CHUNK = 5_000_000


def route_to_tiles(x, y, grid):
    """
    The buffered tiles every point (metres) lies in, found from the grid, not tile by tile.

    :param grid: (xmin, ymin, size, overlap, ncol, nrow) of the tile plan.
    :return: [(tile index row * ncol + col, indices of the points in it)]; a point is in up to
        four tiles (two per axis, since the overlap is less than half the size).
    """
    x0, y0, size, overlap, ncol, nrow = grid
    c0 = np.clip(np.floor((x - x0) / size).astype(np.int64), 0, ncol - 1)
    r0 = np.clip(np.floor((y - y0) / size).astype(np.int64), 0, nrow - 1)
    out = []
    for dr in (-1, 0, 1):
        r = r0 + dr
        ok_r = (r >= 0) & (r < nrow) & (y >= y0 + r * size - overlap) & (y <= y0 + (r + 1) * size + overlap)
        for dc in (-1, 0, 1):
            c = c0 + dc
            ok = ok_r & (c >= 0) & (c < ncol) & (x >= x0 + c * size - overlap) & (x <= x0 + (c + 1) * size + overlap)
            sel = np.flatnonzero(ok)
            if sel.size:
                tid = r[sel] * ncol + c[sel]
                order = np.argsort(tid, kind="stable")
                sel, tid = sel[order], tid[order]
                cuts = np.flatnonzero(np.diff(tid)) + 1
                for part, t in zip(np.split(sel, cuts), tid[np.r_[0, cuts]]):
                    out.append((int(t), part))
    return out


class TileSpill:
    """The points of every buffered tile, split from the input in one pass and kept on disk."""

    def __init__(self, directory: Path, tiles, unit, z_unit, classified, keep_noise, meta):
        self.directory = directory
        self.tiles = tiles
        self.unit, self.z_unit = unit, z_unit
        self.classified = classified
        self.keep_noise = keep_noise
        self.meta = meta  # crs, crs_wkt, sources, name
        self.counts = np.zeros(len(tiles), dtype=np.int64)

    def path(self, index: int) -> Path:
        return self.directory / f"tile_{index}.bin"

    def load(self, tile: Tile):
        """The tile's buffered points in metres, like ``inventory.load_cloud`` returns them."""
        from . import inventory as inv
        from .errors import InputDataError
        from .units import METRES_PER_UNIT

        index = self.tiles.index(tile)
        fp = self.path(index)
        if not fp.exists() or fp.stat().st_size == 0:
            raise InputDataError("no points to process in this tile")
        rec = np.fromfile(fp, dtype=_SPILL)
        cls = rec["c"].copy() if self.classified else None
        xyz = np.column_stack([rec["x"], rec["y"], rec["z"]])
        del rec
        if cls is not None and not self.keep_noise:
            noise = np.isin(cls, inv.NOISE_CLASSES)
            if noise.any():
                xyz, cls = xyz[~noise], cls[~noise]
        if self.unit != "m" or self.z_unit != "m":
            f_xy, f_z = METRES_PER_UNIT[self.unit], METRES_PER_UNIT[self.z_unit]
            xyz = xyz * np.array([f_xy, f_xy, f_z])
        inv._validate_points(xyz, self.meta["name"])
        return inv.LoadedCloud(
            xyz=xyz, classification=cls, units=self.unit, crs=self.meta["crs"],
            crs_wkt=self.meta["crs_wkt"], sources=self.meta["sources"],
        )

    def release(self, tile: Tile) -> None:
        """Delete a tile's spill file once it is processed (frees disk during long runs)."""
        self.path(self.tiles.index(tile)).unlink(missing_ok=True)

    def close(self) -> None:
        shutil.rmtree(self.directory, ignore_errors=True)


SPILL_PREFIX = "fip_tiles_"
_OWNER = "owner.pid"
SPILL_MAX_AGE = 3 * 24 * 3600.0  # s without a change, after which a tile folder is abandoned


def _abandoned(folder: Path) -> bool:
    """Whether the run that wrote this tile folder is gone (killed before it could clean up)."""
    try:
        if time.time() - folder.stat().st_mtime > SPILL_MAX_AGE:
            return True
        if os.name != "posix":  # there, asking whether a process lives could end it
            return False
        pid = int((folder / _OWNER).read_text())
    except (OSError, ValueError):
        return False
    try:
        os.kill(pid, 0)  # sends nothing, only checks
    except ProcessLookupError:
        return True
    except OSError:
        return False
    return False


def remove_abandoned_spills(parent: Path) -> int:
    """Delete tile folders in ``parent`` that an interrupted run left behind (often gigabytes)."""
    from .utils import logger

    removed = 0
    for folder in Path(parent).glob(SPILL_PREFIX + "*"):
        if folder.is_symlink() or not folder.is_dir() or not _abandoned(folder):
            continue
        files = list(folder.iterdir())
        if any(f.name != _OWNER and not re.fullmatch(r"tile_\d+\.bin", f.name) for f in files):
            continue  # not only ours
        shutil.rmtree(folder, ignore_errors=True)
        removed += 1
    if removed:
        logger.info(f"removed {removed} temporary tile folder(s) of interrupted runs from {parent}")
    return removed


def spill_bytes_needed(n_points: int, size: float, overlap: float) -> int:
    """
    Upper bound on the temporary disk a partition needs: every point is written once for each
    buffered tile that contains it, which is at most ((size + 2 * overlap) / size) squared times.
    """
    return int(n_points * _SPILL.itemsize * ((size + 2 * overlap) / size) ** 2)


def check_spill_space(parent: Path, need: int) -> None:
    """Refuse before reading when the temp folder cannot hold the tile files."""
    from .errors import InputDataError

    free = shutil.disk_usage(parent).free
    if need > free:
        gb = 1e9
        raise InputDataError(
            f"splitting the cloud into tiles needs about {need / gb:.1f} GB of temporary disk "
            f"space, but only {free / gb:.1f} GB is free in {parent}. Free some space, or point "
            "TMPDIR at a bigger disk (for example: TMPDIR=/data/tmp fip inventory ...)."
        )


def partition_las(
    inputs,
    tiles,
    unit: str,
    *,
    units: str = "auto",
    keep_noise: bool = False,
    check_frames: bool = True,
    chunk_size: int = DEFAULT_CHUNK,
    spill_dir=None,
) -> TileSpill:
    """
    Read LAS/LAZ input(s) once and split their points into the tiles' buffered boxes.

    ``run_tiled`` used to re-read and crop the whole file for every tile; this streams the
    file a chunk at a time, writes each point to the (up to four) tiles that need it, and
    holds one chunk in memory. Disk use is about 25 bytes per point plus the overlap share.
    Applies what ``load_cloud`` applies to a read: unit conversion, noise removal, CRS and
    frame checks, and the geographic-coordinates refusal.

    :param unit: the input's length unit as ``cloud_extent`` resolved it.
    :param units: the unit the user asked for (``auto`` lets the header's vertical unit count).
    :param spill_dir: parent folder of the temporary files (default: the system temp folder).
    :raises InputDataError: unreadable file, longitude/latitude data, conflicting CRS or frames.
    """
    import laspy

    from . import inventory as inv
    from .crs import from_las_header
    from .errors import InputDataError
    from .units import METRES_PER_UNIT
    from .utils import logger

    files = inv.expand_inputs(inputs)
    if check_frames and len(files) > 1:
        inv.separate_frames([(p, inv._file_extent(p, None), inv._las_crs(p)) for p in files])
    infos = []
    for p in files:
        try:
            with laspy.open(str(p)) as fh:
                infos.append(from_las_header(fh.header))
        except Exception as exc:
            raise InputDataError(f"{p.name}: cannot read the LAS/LAZ header: {exc}") from exc
        if infos[-1].geographic:
            raise InputDataError(
                f"{p.name}: coordinates are longitude/latitude ({infos[-1].crs or 'geographic CRS'}). "
                "Reproject to a projected CRS in metres or feet (e.g. UTM) first, "
                "e.g. with PDAL or LAStools."
            )
    crss = {i.crs for i in infos if i.crs}
    if len(crss) > 1:
        raise InputDataError(f"input files use different coordinate systems {sorted(crss)}")
    z_declared = {i.z_units for i in infos if i.z_units}
    z_unit = unit if (units not in (None, "", "auto") or not z_declared) else z_declared.pop()
    if z_unit != unit:
        logger.warning(f"horizontal units {unit} but vertical units {z_unit} (from header); converting each")

    ncol, nrow = tiles[-1].col + 1, tiles[-1].row + 1
    size = tiles[0].core[2] - tiles[0].core[0]
    overlap = tiles[0].core[0] - tiles[0].buffered[0]
    grid = (tiles[0].core[0], tiles[0].core[1], size, overlap, ncol, nrow)
    f_xy = METRES_PER_UNIT[unit]

    parent = Path(spill_dir) if spill_dir else Path(tempfile.gettempdir())
    remove_abandoned_spills(parent)
    total = 0
    for p in files:
        with laspy.open(str(p)) as fh:
            total += int(fh.header.point_count)
    check_spill_space(parent, spill_bytes_needed(total, size, overlap))
    directory = Path(tempfile.mkdtemp(prefix=SPILL_PREFIX, dir=parent))
    (directory / _OWNER).write_text(str(os.getpid()))
    name = files[0].name if len(files) == 1 else f"{len(files)} files"
    spill = TileSpill(
        directory, list(tiles), unit, z_unit, classified=True, keep_noise=keep_noise,
        meta=dict(name=name, crs=next(iter(crss), None),
                  crs_wkt=next((i.wkt for i in infos if i.wkt), None), sources=[str(f) for f in files]),
    )
    t0 = time.perf_counter()
    file_classified = []
    try:
        for p in files:
            any_class = False
            with laspy.open(str(p)) as fh:
                for chunk in fh.chunk_iterator(int(chunk_size)):
                    x, y, z = np.asarray(chunk.x), np.asarray(chunk.y), np.asarray(chunk.z)
                    cls = np.asarray(chunk.classification, dtype=np.uint8)
                    ok = np.isfinite(x) & np.isfinite(y) & np.isfinite(z)
                    if not ok.all():
                        x, y, z, cls = x[ok], y[ok], z[ok], cls[ok]
                    any_class |= bool(cls.any())  # all-zero = never classified
                    for index, sel in route_to_tiles(x * f_xy, y * f_xy, grid):
                        rec = np.empty(sel.size, dtype=_SPILL)
                        rec["x"], rec["y"], rec["z"], rec["c"] = x[sel], y[sel], z[sel], cls[sel]
                        with open(spill.path(index), "ab") as out:
                            out.write(rec.tobytes())
                        spill.counts[index] += sel.size
            file_classified.append(any_class)
    except InputDataError:
        spill.close()
        raise
    except OSError as exc:
        spill.close()
        if exc.errno == errno.ENOSPC:
            raise InputDataError(
                f"the disk filled up while writing the tile files in {parent}. Free some space "
                "or point TMPDIR at a bigger disk."
            ) from exc
        raise InputDataError(f"cannot read LAS/LAZ or write tile files: {exc}") from exc
    except Exception as exc:
        spill.close()
        raise InputDataError(f"cannot read LAS/LAZ: {type(exc).__name__}: {exc}") from exc
    spill.classified = all(file_classified)
    if any(file_classified) and not spill.classified:
        logger.warning("only some files are classified; ignoring the classification")
    logger.info(
        f"read {name} once and split it into {len(tiles)} tiles in {time.perf_counter() - t0:.1f}s "
        f"({int(spill.counts.sum()):,} tile points incl. overlap, "
        f"{spill.counts.sum() * _SPILL.itemsize / 1e9:.1f} GB temporary)"
    )
    return spill


# --- running the stages tile by tile -------------------------------------------------------


def run_tiled(
    inputs,
    size: float,
    overlap: float,
    gp,
    sp,
    fp,
    *,
    reader: str | None = None,
    units: str = "auto",
    keep_points: bool = False,
    keep_noise: bool = False,
    reader_options: dict | None = None,
    cloud=None,
    check_frames: bool = True,
    center_hints: np.ndarray | None = None,
    progress=None,
):
    """
    Run ``inventory.process_cloud`` on every buffered tile and assemble one result.

    LAS/LAZ inputs are read once, split into per-tile spill files and loaded tile by tile (peak
    memory: one buffered tile; temporary disk: about 25 bytes per point); other formats are
    loaded once and sliced. A tile keeps only the records whose (x, y) it
    owns; ``dedupe_stems`` then removes a stem fitted twice across a core edge. Tiles with no
    points or no tree clusters are skipped, with the reason in their summary.

    :param cloud: an already loaded cloud (``inventory.LoadedCloud``) for formats that cannot
        be cropped while reading, so the caller and this function do not both load it.
    :return: (records with global ids 1..N and ``extra["tile"]``, ``extra["tile_tree_id"]``;
        one summary dict per tile: name, core, points, trees, seconds, skipped)
    """
    from . import inventory as inv
    from .utils import logger

    reader_options = reader_options or {}
    probe = None if (reader or cloud is not None) else cloud_extent(inputs, units)
    whole = cloud
    if probe is not None:
        extent, unit = probe
    else:
        logger.info(
            "this format cannot be cropped while reading: the whole cloud is loaded once, "
            "then processed tile by tile (ground filtering and segmentation still per tile)"
        )
        if whole is None:
            whole = inv.load_cloud(
                inputs, reader=reader, units=units, keep_noise=keep_noise,
                check_frames=check_frames, **reader_options,
            )
        lo, hi = whole.xyz[:, :2].min(axis=0), whole.xyz[:, :2].max(axis=0)
        extent = (float(lo[0]), float(lo[1]), float(hi[0]), float(hi[1]))
    tiles = plan_tiles(extent, size, overlap)
    logger.info(f"{len(tiles)} tiles of {size:g} m with {overlap:g} m overlap")
    spill = None
    if whole is None:
        spill = partition_las(
            inputs, tiles, unit, units=units, keep_noise=keep_noise, check_frames=check_frames,
            chunk_size=int(reader_options.get("chunk_size", DEFAULT_CHUNK)),
        )
    try:
        return _run_tiles(tiles, spill, whole, gp, sp, fp, keep_points, center_hints, progress)
    finally:
        if spill is not None:
            spill.close()


def _run_tiles(tiles, spill, whole, gp, sp, fp, keep_points, center_hints, progress):
    """The per-tile loop of :func:`run_tiled`; tiles come from ``spill`` or slice ``whole``."""
    import time

    from . import inventory as inv
    from .errors import InputDataError, StageError
    from .utils import logger

    results, summaries = [], []
    for tile_index, t in enumerate(tiles, start=1):
        if progress:
            progress((tile_index - 1) / len(tiles), f"stem tile {tile_index}/{len(tiles)}: {t.name}")
        t0 = time.perf_counter()
        info = dict(name=t.name, core=[round(v, 3) for v in t.core], points=0, trees=0,
                    seconds=0.0, skipped="")
        summaries.append(info)
        try:
            if whole is None:
                tile_cloud = spill.load(t)
                xyz, cls = tile_cloud.xyz, tile_cloud.classification
            else:
                x0, y0, x1, y1 = t.buffered
                x, y = whole.xyz[:, 0], whole.xyz[:, 1]
                m = (x >= x0) & (x <= x1) & (y >= y0) & (y <= y1)
                if not m.any():
                    raise InputDataError("no points to process in this tile")
                xyz = whole.xyz[m]
                cls = whole.classification[m] if whole.classification is not None else None
            info["points"] = int(len(xyz))
            tile_hints = center_hints
            if center_hints is not None:
                x0, y0, x1, y1 = t.buffered
                center_hints = np.asarray(center_hints, dtype=float)
                inside_hints = (
                    (center_hints[:, 0] >= x0) & (center_hints[:, 0] <= x1)
                    & (center_hints[:, 1] >= y0) & (center_hints[:, 1] <= y1)
                )
                tile_hints = center_hints[inside_hints]
            records = inv.process_cloud(
                xyz, cls, gp, sp, fp, keep_points=keep_points, center_hints=tile_hints
            )
            if spill is not None:
                spill.release(t)
        except (InputDataError, StageError) as exc:
            if not _empty_tile(exc):
                # out of memory, a read error, a units/CRS conflict: never a partial result
                hint = (
                    "; the tile is too large for memory: use a smaller --tile"
                    if "MemoryError" in str(exc) else ""
                )
                raise type(exc)(*_error_args(exc, f"tile {t.name}: ", hint)) from exc
            info["skipped"] = str(exc)
        info["seconds"] = round(time.perf_counter() - t0, 1)
        if info["skipped"]:
            logger.info(f"tile {t.name}: skipped, nothing to measure ({info['skipped']})")
            continue
        results.append((t, records))
        logger.info(
            f"tile {t.name}: {info['points']:,} points, {len(records)} clusters, "
            f"{info['seconds']:.0f} s"
        )
    if not results:
        raise InputDataError(
            "no tile has anything to measure: " + "; ".join(
                f"{i['name']}: {i['skipped']}" for i in summaries[:5]
            )
        )
    kept = assemble(results)
    counts: dict[str, int] = {}
    for r in kept:
        counts[r.extra["tile"]] = counts.get(r.extra["tile"], 0) + 1
    for info in summaries:
        info["trees"] = counts.get(info["name"], 0)
    if progress:
        progress(1.0, f"merged {len(kept)} stem candidates from {len(tiles)} tiles")
    return kept, summaries


#: messages of tiles that simply hold nothing to measure (an edge of the cloud, open ground)
_EMPTY_TILE = (
    "no points to process",
    "contains no valid points",
    "a forest plot needs far more",
    "vertical extent is only",
    "every point was classified as ground",
    "ground points found",
    "points between",
    "points after voxel_size",
    "no tree instances found",
)


def _empty_tile(exc: Exception) -> bool:
    return "MemoryError" not in str(exc) and any(m in str(exc) for m in _EMPTY_TILE)


def _error_args(exc: Exception, prefix: str, suffix: str) -> tuple:
    from .errors import StageError

    if isinstance(exc, StageError):
        return (exc.stage, prefix + str(exc).split("] ", 1)[-1] + suffix)
    return (prefix + str(exc) + suffix,)


def _file_boxes(inputs, unit: str) -> list[tuple]:
    """(file, XY box in metres) of every LAS/LAZ input, from the headers."""
    import laspy

    from .inventory import expand_inputs
    from .units import to_metres

    out = []
    for p in expand_inputs(inputs):
        with laspy.open(str(p)) as fh:
            lo, hi = fh.header.mins, fh.header.maxs
        out.append((p, tuple(float(to_metres(v, unit)) for v in (lo[0], lo[1], hi[0], hi[1]))))
    return out


def _overlaps(a: Box, b: Box) -> bool:
    return a[0] <= b[2] and b[0] <= a[2] and a[1] <= b[3] and b[1] <= a[3]


#: a tile also keeps records this far outside its core (m): each tile places an edge stem a
#: little differently (its own ground model), so both could put it in the other's core
EDGE_MARGIN = 0.5


def assemble(results, margin: float = EDGE_MARGIN):
    """
    One result from the tiles' records: each tile keeps the records within ``margin`` of its
    core; records of different tiles closer than max(margin, either fitted radius) are one
    stem, of which one is kept (a measured one before one without a DBH before a rejected
    one, then the one its own tile owns, then the better supported); ``dedupe_stems`` then removes overlapping stems; ids become 1..N.

    :param results: [(Tile, records of that tile)] with tile-local ids.
    """
    import math

    from . import canopy
    from . import inventory as inv

    cands = []
    for t, records in results:
        x0, y0, x1, y1 = t.core
        for r in records:
            if not (math.isfinite(r.x) and math.isfinite(r.y)):
                continue
            inside = (t.col == 0 or r.x >= x0 - margin) and (t.last_col or r.x < x1 + margin) and (
                t.row == 0 or r.y >= y0 - margin) and (t.last_row or r.y < y1 + margin)
            if not inside:
                continue
            r.extra["tile"] = t.name
            r.extra["tile_tree_id"] = int(r.tree_id)
            support = r.n_band_points * r.inlier_ratio if r.fitted else 0.0
            rank = 0 if r.fitted else 1 if r.located else 2
            cands.append((rank, not t.owns(r.x, r.y), -support, len(cands), r))
    # a tree recovered by limb removal gives way to one that another tile fitted normally
    normal = [r for *_, r in cands if r.fitted and not inv.is_recovered(r)]
    cands = [
        c for c in cands
        if not inv.is_recovered(c[-1]) or not any(
            k.extra["tile"] != c[-1].extra["tile"]
            and math.hypot(k.x - c[-1].x, k.y - c[-1].y) < max(margin, (k.dbh + c[-1].dbh) / 2)
            for k in normal
        )
    ]
    cands.sort(key=lambda c: c[:4])
    kept = []
    for *_, r in cands:
        reach = max(margin, r.dbh / 2 if r.fitted else 0.0)
        dup = any(
            k.extra["tile"] != r.extra["tile"]
            and math.hypot(k.x - r.x, k.y - r.y) < max(reach, k.dbh / 2 if k.fitted else 0.0)
            for k in kept
        )
        if not dup:
            kept.append(r)
    kept.sort(key=lambda r: (r.extra["tile"], r.extra["tile_tree_id"]))
    # global ids before dedupe (it tracks records by id, and tile ids repeat), then again after
    for i, r in enumerate(kept, start=1):
        r.tree_id = i
    kept = canopy.drop_neighbours(inv.dedupe_stems(kept))
    for i, r in enumerate(kept, start=1):
        r.tree_id = i
    return kept
