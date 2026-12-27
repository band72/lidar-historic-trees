[← README](../README.md) · [Install](install.md) · [Quick start](quick-start.md) · [Web app](web-app.md) · [Command line](command-line.md) · [Input data](input-data.md) · **Outputs** · [Configuration](configuration.md) · [How it works](how-it-works.md) · [Calibration](calibration.md) · [Plugins](plugins.md) · [Troubleshooting](troubleshooting.md) · [Development](development.md)

# Outputs

## `trees.csv`: one row per tree

Lengths are in the output unit named in the `length_unit` column: metres by default, or feet ([details](input-data.md#metres-and-feet)). Failed trees are included, with a reason, unless you pass `-E csv.include_failed=false`.

| Column | Meaning |
|---|---|
| `tree_id` | Tree number |
| `status` | `ok`, `warning` (measured, but check `message`), `failed` (not measurable; see `message`), `excluded` (removed by a reviewer) or `added` (rejected by the checks but kept as a tree by a reviewer: a position without a DBH) or `canopy` (no trunk measured, but it rises into a tree crown: a low-probability position whose DBH is only [estimated from the crown](how-it-works.md#no-trunk-found-use-the-canopy)) |
| `length_unit` | `m`, `ft` or `us_ft`: the unit of every length column below |
| `x`, `y` | Stem centre at breast height, in the input coordinate system |
| `ground_z` | Terrain elevation under the stem |
| `breast_height` | Height used (e.g. 1.3) |
| `bh_elevation` | **Absolute elevation of the DBH plane** = `ground_z + breast_height` |
| `dbh`, `dbh_cm`, `dbh_in` | DBH in the length unit, in cm, and in inches |
| `dbh_se` | Standard error of the DBH (includes the unseen-part allowance below) |
| `view_sd` | The part of that error that comes from the stem's unseen side (0 for a stem seen all round) |
| `ci_low`, `ci_high` | Confidence interval bounds |
| `confidence`, `ci_method` | Interval level and method |
| `n_points`, `n_band_points` | Points in the stem candidate, and in the breast-height band. With a full-height tapered fit, the fit uses the candidate's 1–4 m slice while `n_band_points` still counts only breast-height returns |
| `band_half_width` | Half-height of the breast-height window used; a full-height taper instead fits the segmented 1–4 m stem slice |
| `dbh_method` | `breast-height band`; `taller window (taper)` for a partly seen stem completed with `--complete-partial`; `full-height taper` for the airborne fit over the 1–4 m slice; `visible width (lower bound)` for a stem seen over too little of its circumference to fix the diameter ([details](how-it-works.md), "Stems seen through a gap"); `canopy allometry (estimate)` for a `canopy` tree: a rough value from the crown, not a measurement. `crown_height_m` and `crown_diameter_m` hold what it was worked out from |
| `inlier_ratio` | Share of points used by the fit that fall on the fitted stem surface (breast-height band normally; full 1–4 m slice for a full-height taper) |
| `rmse` | Fit residual (m) |
| `arc_coverage`, `max_gap_deg` | How much of the stem circumference was scanned, and the largest unscanned gap |
| `tilt_deg`, `axis_x/y/z` | Stem lean |
| `message` | Warnings or the reason a fit failed |
| `cluster_id` | Segmentation cluster (differs from `tree_id` when merged trees were split apart) |
| `large_tree` | `yes` when the DBH is at least `fit.large_tree_dbh` (default 0.5 m, about 20 in) |
| `dbh_offset_cm` | The [DBH offset](calibration.md#dbh-offset-removing-a-bias-measured-in-the-field) applied to this tree (only when one is set) |
| `ground_offset_m` | The ground level used for this stem minus the level of the ground around it (a plane through the ground points within 3 m, so slopes are followed). Beyond ±0.5 m (`fit.ground_check_tolerance`) the tree gets a `warning`: breast height, and so the DBH, may be taken at the wrong level (set `fit.correct_ground_offset: true` to automatically re-fit against the local 3 m plane). On the test drive, 3 of 107 trees of one segment (one 1.7 m off); the rest within 0.31 m |
| `crown_share` | Share of the material 2.5 m and higher within 3 m of the stem that lies away from the stem column: 0.5-0.9 under a crown, near 0 for a bare column (a pole, a dead snag, or a trunk whose crown is above the scanner's view) |
| `visible_height_m` | Top of what the scanner saw above the stem (99th percentile within 1 m of it), in metres. A vehicle lidar often cannot see crown tops, so this is a lower bound on tree height, not the height |
| `shaft_followed` | `yes` for a tree the checks rejected and the [second look](how-it-works.md#second-look-at-rejected-trunks) kept; always a `warning`, with the original rejection reason in `message`. Only present when there is such a tree |
| `rain_filtered` | `yes` for a tree that fitted only after its limb points were removed ([limb removal](how-it-works.md#limb-removal-for-rejected-clusters)); always a `warning`, with the original rejection reason in `message`. Only present when there is such a tree |
| `exclusion_reason` | The reviewer's reason for an `excluded` or `added` tree |
| `basal_area_m2`, `basal_area_ci_low_m2`, `basal_area_ci_high_m2` | Basal area and its interval |

## `trees.dxf`: CAD drawing (metres or feet)

Each tree's DBH is drawn as a **circle with diameter = DBH, lying flat in a horizontal plane**. `-E dxf.z_mode=...` sets where that plane is:

| `z_mode` | The circle's z |
|---|---|
| `elevation` (default) | The actual elevation of breast height (`bh_elevation`), so circles float at true height above the terrain |
| `height` | Breast height above ground (e.g. 1.3) for every tree |
| `plan` | 0, a flat 2D plan |

Layers:

| Layer | Content |
|---|---|
| `FIP_DBH` | DBH circles of `ok` trees (green) |
| `FIP_DBH_WARN` | DBH circles of `warning` trees (yellow) |
| `FIP_CI` | Dashed circles at the lower and upper CI bounds |
| `FIP_CENTER` | Stem centre points |
| `FIP_LABEL` | Text such as `T12 34.2cm [33.1-35.3]` |
| `FIP_AXIS` | Line from the ground to breast height (elevation mode only) |
| `FIP_ADDED` | A cross at each position a reviewer added with *This is a tree* (no DBH) |
| `FIP_CANOPY` | A grey cross at each `canopy` tree, labelled with the DBH estimated from its crown |

Each DBH circle also carries extended data (XDATA, application id `FIP`): the tree id, DBH, CI, status and units. In feet the drawing's units are set to feet (or US survey feet for `us_ft`), and labels show inches. Other options: `include_ci`, `include_labels`, `include_axis`, `text_height`, `units`.

## `trees.geojson`: for GIS (`-e geojson`)

One feature per tree, with DBH, CI, status and metric properties, for QGIS, ArcGIS or web maps:
- `-E geojson.geometry=point` (default): a point at `[x, y, bh_elevation]`
- `-E geojson.geometry=circle`: the DBH cross-section as a polygon, so stems draw to scale on a map (`-E geojson.circle_vertices=36` sets its smoothness)

Failed trees are left out unless you pass `-E geojson.include_failed=true`.

The input's CRS is recorded (override with `-E geojson.crs=EPSG:xxxx`). Projected coordinates are written as they are for desktop GIS consumers. For RFC 7946 consumers that require WGS84 coordinates, install the `gis` extra and use `-E geojson.to_wgs84=true`; the output uses CRS84 longitude/latitude.

## `trees.laz`: segmented point cloud (`-e points`)

Every point of every tree, at its **real elevation**, with extra dimensions `tree_id` and `height_above_ground`. Open it in CloudCompare or QGIS and colour by `tree_id` to check the segmentation against the table. Format: `-E points.format=laz|las|ply`. The input CRS is written into LAS/LAZ files. It contains the height slice that was segmented (`segment.min_z`..`max_z`), not the whole input cloud.

## `run.json` and `trees.prj`

Every run also writes:
- **`run.json`**: the software version, time, input files, input and output units, CRS, all parameters, the result summary, and every output file with its size and SHA-256 checksum, so a result can be traced and verified later
  When a run looks like crowns fitted as stems (see [Airborne canopy screening](web-app.md#airborne-canopy-screening-and-stem-attempt)), a `warnings` entry says so.
  Under `parameters` it also records `points`, `peak_memory_gb` and `peak_bytes_per_point` (the run's actual memory use; the test drive: 160 bytes per point), and for tiled runs the tiles.
- **`trees.prj`**: the coordinate system as WKT (when known), which lets GIS software place `trees.csv` and the DXF correctly

## CSV options

`-E csv.delimiter=comma|semicolon|tab`, `-E csv.decimal=point|comma` (use `semicolon` + `comma` for Excel in German, French and similar locales), `-E csv.precision=4`, `-E csv.include_failed=true|false`, `-E csv.units=auto|m|ft|us_ft`.

## `fip.log`

A detailed log of the run: every stage, its timing, warnings, and for each failed tree the reason. Unexpected errors include a full traceback. The web app logs to `fip_output/app.log` when run from source. Installed copies log to `%LOCALAPPDATA%\LiDARTreeInventory\logs` on Windows and `~/.local/state/lidar-tree-inventory/logs` on Linux.
