[← README](../README.md) · [Install](install.md) · [Quick start](quick-start.md) · [Web app](web-app.md) · **Command line** · [Input data](input-data.md) · [Outputs](outputs.md) · [Configuration](configuration.md) · [How it works](how-it-works.md) · [Calibration](calibration.md) · [Plugins](plugins.md) · [Troubleshooting](troubleshooting.md) · [Development](development.md)

# Using the command line

Run `fip --help` for the command list, and `fip <command> --help` for a command's options.

| Command | Purpose |
|---|---|
| `fip` (no arguments) or `fip app` | Start the web app |
| `fip inventory INPUT` | Full inventory: CSV + DXF (+ other exports) |
| `fip calibrate TREES_CSV FIELD_CSV` | Estimate the systematic uncertainty from field data |
| `fip georeference TREES_CSV -t TRAJ -g GNSS` | Latitude/longitude for every tree of a locally registered (SLAM) run, plus GPX for the field |
| `fip drive FOLDER -g GNSS` | A whole drive: measure, georeference and merge every segment ([details](#fip-drive)) |
| `fip merge RUN...` | Merge georeferenced runs into one map ([details](#fip-merge)) |
| `fip plugins` | List readers, exporters and metrics |
| `fip demo-data OUTPUT` | Write a synthetic plot with true DBH values (`--n-trees`, `--seed`; `.ply` or `.npy`) |
| `fip self-test` | Check the installation (`--skip-app` skips the web app check) |
| `fip instance`, `fip dbh` | The original research pipeline (unchanged) |

## `fip inventory`

```bash
fip inventory INPUT... [options]     # one or more files, or a folder of tiles
```

| Option | Description |
|---|---|
| `-o, --output DIR` | Output folder (default `fip_output`). It holds the exports and `fip.log` |
| `-c, --config FILE` | YAML/JSON settings file, see [Configuration](configuration.md) |
| `-e, --export NAME` | Exporter to run; repeatable: `csv`, `dxf`, `geojson`, `points` or a plugin. Default: `-e csv -e dxf` |
| `-E, --export-option NAME.KEY=VALUE` | Exporter option, e.g. `-E dxf.z_mode=plan`; repeatable |
| `--reader NAME` | Force a reader (normally picked from the file extension) |
| `-R, --reader-option KEY=VALUE` | Reader option, e.g. `-R topic=/points`; repeatable |
| `--plugin-dir DIR` | Load extra plugins from this folder; repeatable |
| `-u, --units auto\|m\|ft\|us_ft` | Length unit of the input (`auto` = from the LAS header, else metres), and of `--breast-height`, `--model-sd` and `--crop` (see [Metres and feet](input-data.md#metres-and-feet)) |
| `--crop XMIN,YMIN,XMAX,YMAX` | Process only this box (input coordinates); LAS is cropped while reading |
| `--ground-source auto\|csf\|classification` | Ground from the file's classification if present (`auto`), always CSF, or require the classification |
| `--crs EPSG:xxxx` | Coordinate system to record in the outputs (default: from the file header) |
| `--keep-noise` | Keep points classified as noise (ASPRS 7/18) |
| `--output-units m\|ft\|us_ft` | Length unit of the exports (default: same as `--units`) |
| `--breast-height H` | Override the breast height (in `--units`; default 1.3 m, or 4.5 ft for feet) |
| `--confidence P` | Override the confidence level, e.g. `0.9` |
| `--ci-method analytic\|bootstrap` | Override the CI method |
| `--same-frame` | Several files without a coordinate system that each start at (0, 0) are refused as separate SLAM runs; use this when they really share one frame |
| `--no-memory-check` | Process even when the estimated memory need (about 220 bytes per point, or the clustering step's neighbour arrays) exceeds the memory available |
| `--tile SIZE` | Process a large cloud as square tiles of `SIZE` m (at least 20), each with an overlap buffer, and write one result ([details](#large-clouds-tiles)) |
| `--tile-overlap M` | Buffer around each tile, in m (default 10; at least 5, less than half the tile) |
| `-p, --profile NAME` | Start from a [site profile](web-app.md#site-profile-and-scanner) (`"Roadside / Farmstead"`, `Shrubs`, ..., one you saved, or a profile file such as `park.json`); `-c` files and other options override its values. Recorded in `run.json` |
| `--scanner NAME` | [Scanner profile](web-app.md#site-profile-and-scanner): `vehicle` (default), `backpack`, `tripod` or `drone`. Recorded in `run.json` |
| `--complete-partial` | Complete stems seen from one side by measuring over a taller window ([details](how-it-works.md#stems-that-are-only-partly-visible)) |
| `--model-sd S` | Override the systematic uncertainty (in `--units`) |
| `--dbh-offset-cm CM` | Add this many cm (±2) to every DBH and its interval, to remove a bias measured in the field ([DBH offset](calibration.md#dbh-offset-removing-a-bias-measured-in-the-field)); `fip calibrate` suggests it |
| `--exclusions FILE` | Reapply a saved review: the `exclusions.json` of an earlier run (or its folder), with its exclusions and *This is a tree* additions. Trees are matched by stem position, so this works after changing settings or with `--tile` |
| `--log-level trace\|debug\|info\|warn` | Console verbosity (the log file always has full detail) |

Examples:

```bash
# every format: table, CAD, GIS circles, and the segmented cloud for checking in CloudCompare
fip inventory plot.laz -o out -e csv -e dxf -e geojson -e points -E geojson.geometry=circle

# a 50 m plot cut from a large State Plane tile; units and CRS come from the header
fip inventory big_tile.laz -o out --crop 656100,1312300,656264,1312464

# a folder of tiles, European Excel CSV, DXF as a flat 2D plan
fip inventory tiles/ -o out -E csv.delimiter=semicolon -E csv.decimal=comma -E dxf.z_mode=plan

# a US plot in feet: 4.5 ft breast height, 90 % intervals, bootstrap; outputs in feet and inches
fip inventory plot.laz -o out --units ft --confidence 0.9 --ci-method bootstrap

# everything from a settings file
fip inventory plot.laz -o out -c config/inventory.yaml
```

Exit codes: `0` success, `2` invalid input or settings (with a clear message), `1` unexpected error (full traceback in `fip.log`), `3` the trees were measured but at least one export format could not be written (the others were; `run.json` and `fip.log` say which failed and why).

## Large clouds: tiles

A cloud too large for memory (a big terrestrial or airborne LAS, a long drive stitched as one cloud) can be processed tile by tile:

```bash
fip inventory big.laz -o out --tile 100            # 100 m tiles, 10 m overlap
fip inventory big.laz -o out --tile 60 --tile-overlap 15
```

The cloud's extent is divided into square tiles of `SIZE` m. Each tile is processed (ground, heights, segmentation, fit) over the tile plus an overlap buffer on every side, and keeps only the trees whose stem centre lies in the tile itself, so every tree is measured with its surroundings and counted once. A stem fitted twice across a tile edge is removed as a duplicate. The result is the usual set of files: `trees.csv` gains the columns `tile` (e.g. `r2c3`) and `tile_tree_id`, and `run.json` lists every tile with its points, trees, run time and, for a skipped tile (no points, or only an edge of the cloud), the reason.

- **Memory and disk.** A LAS/LAZ file is read **once**, a chunk at a time, and its points are split into one temporary file per tile (about 25 bytes per point, plus the overlap share; 4-5 times faster to read than cropping the file again for every tile, and the gain grows with the number of tiles). Each tile is then loaded from its own file, so memory is that of one tile with its buffer. The temporary files go to the system temp folder (set `TMPDIR` to use a bigger disk) and are deleted afterwards; the run checks the free space first and stops with a clear message if it is too small. Other formats (PLY, NPY, text, ROS bags) cannot be read in chunks: they are loaded once, then processed tile by tile, which still keeps the ground filtering and segmentation per tile.
- **The overlap** must cover everything a tree's measurement looks at: its cluster in the 1-4 m slice, and 3 m around the stem for the roof and crown checks. 10 m does for most trees; raise it for very wide crowns. A tree whose cluster reaches farther than the overlap from its stem may be measured differently near a tile edge.
- `--tile` cannot be combined with `--crop`.
- **Tiled results are close to, not identical with, an untiled run.** The ground filter fits its cloth to the extent it is given, so each tile's ground model differs from the whole cloud's: by a few mm for most trees, but by 1.1-1.9 m under three trees of the test segment (for the one checked, the untiled run was the wrong one). The DBH of messy, one-sided stems responds to such changes: several changed by 7-23 cm at the same position. On segment 360-480 s of the test drive (45 M points, 60 m tiles): peak memory 6.9 GB → 3.9 GB, run time 2:41 → 4:19 (buffers are processed twice); 88 of the 107 untiled trees matched within 0.3 ft and 1 cm of DBH, 103 trees in total. The differences were spread over the tiles, not at their edges, so the overlap is not the cause. Use the largest tiles memory allows, and check trees whose `ground_z` differs from their neighbours'.
- **Tile edges.** Each tile also keeps the trees fitted up to 0.5 m outside its core, and records of different tiles within 0.5 m (or a stem radius) of each other are one tree, so a stem on an edge is kept exactly once even when the two tiles place it slightly differently.
- **Errors.** A tile with nothing to measure (only an edge of the cloud, open ground) is skipped and listed in `run.json`. Anything else in a tile (out of memory, a read error) stops the run, naming the tile, rather than giving a partial result; for out of memory, use a smaller `--tile`.
- **A drive** is still best processed in segments (one KISS-ICP run each, georeferenced separately) and merged, in one go with [`fip drive`](#fip-drive): separate segments limit odometry drift and GNSS alignment errors to each segment.

## `fip app`

| Option | Description |
|---|---|
| `--port N` | Port (default 8501; the next free port is used if it's taken) |
| `--no-browser` | Don't open a browser window |
| `--address A` | `127.0.0.1` (default, this computer only), or `0.0.0.0` to share on your network |
| `--plugin-dir DIR` | Extra plugins |

## `fip calibrate`

```bash
fip calibrate out/trees.csv field_measurements.csv [--dbh-unit auto|m|cm|in|ft] [--xy-unit m|ft|us_ft] [--max-distance 0.5] [--current-model-sd 0.005] [--current-dbh-offset-cm CM]
```

See [section 9](calibration.md).

## `fip georeference`

A SLAM or KISS-ICP run is in local metres (origin at the first scan). If GNSS was recorded during the drive, this gives every tree a latitude and longitude, so you can find the trees again in the field:

```bash
fip georeference out/trees.csv -t segment_trajectory.csv -g drive.bag -o out
```

| Option | Description |
|---|---|
| `-t, --trajectory FILE` | Scanner trajectory CSV `time_s,x,y[,z]` in the same local frame (written by `scripts/register_rosbag_kiss_icp.py`) |
| `-g, --gnss FILE` | GNSS fixes: a CSV `time_s,lat,lon[,alt,h_sd]`, a ROS bag or a ROS2 bag folder with `sensor_msgs/NavSatFix` |
| `--gnss-topic T` | Use only these NavSatFix topics (default: all; two antennas are pooled) |
| `-a, --alignment FILE` | Reuse the `georef.json` of an earlier run instead of fitting |
| `-o, --output DIR` | Output folder (default: next to `TREES_CSV`) |

It fits a 2D rotation and shift (no scale; lidar odometry is metric) from the trajectory to the fixes recorded at the same times, dropping outlier fixes, and writes:

- `trees_wgs84.csv`: every column of `trees.csv` plus `lat`, `lon` and `position_sd_m`
- `trees_wgs84.geojson`: measured trees as WGS84 points (RFC 7946), for any GIS or phone map app
- `trees.gpx`: waypoints named `T12 26cm` (`T12 >=24cm` for a lower-bound DBH, `T40 added` for a tree kept by a reviewer, `T41 canopy` for a crown without a measured trunk), for a handheld GPS or a phone app (OsmAnd, Gaia GPS, SW Maps)
- `field_sheet.csv`: one row per tree, named as in the GPX, with blank columns `tape_dbh_cm`, `is_tree`, `species`, `notes` to fill in on site ([field check](#field-check))
- `georef.json`: the transform, residuals and accuracy; `gnss_fixes.csv`: the fixes used

Accuracy is that of the GNSS. Standalone fixes (no RTK) are good to about ±1 m, and the offset between the GNSS antenna and the lidar (not modelled) adds to that. The fit's residual RMS shows how well the run's shape matches the GNSS track. It cannot reveal a constant GNSS bias. Heights are not georeferenced.

The app does the same on the **Map** tab (*Georeference: satellite map and GPX*): choose the trajectory and the GNSS file (or a `georef.json`), and the trees are shown on satellite imagery (tiles loaded by your browser from Esri's public service; OpenStreetMap when switched off), with the GPX, GeoJSON, CSV and field sheet to download.

## `fip drive`

A whole drive in one command: every segment measured on its own, georeferenced, and merged.

```bash
fip drive drive_folder/ -g drive.bag -o drive_output --profile "Roadside / Farmstead"
```

`drive_folder/` holds the segments as written by `scripts/register_rosbag_kiss_icp.py`: each point cloud (`segment_0-120s.laz`) with its trajectory next to it (`segment_0-120s_trajectory.csv`). For each segment it runs `fip inventory` and `fip georeference` into `drive_output/<segment>/`, then `fip merge` into `drive_output/merged/` (the files described below). A segment that fails or has no trees is reported and skipped. Options: `-c` settings file, `--profile`, `--scanner`, `--output-units`, `--gnss-topic`, `--distance` (merge distance).

## `fip merge`

Long drives are processed in segments (one KISS-ICP run each), each in its own local frame. After `fip georeference` on every segment, this makes **one map of the whole drive**:

```bash
fip merge drive/segment_*/ -o drive/merged
```

Writes `trees_merged_wgs84.csv` (with `utm_e`, `utm_n` and the EPSG code of the UTM zone, plus `run`, `run_tree_id` and `also_seen_in`), `trees_merged_wgs84.geojson`, `trees_merged.gpx`, `field_sheet.csv`, `trees.dxf` on the UTM grid (opens in place in CAD/GIS with that CRS) and `merge_report.json`.

A tree seen in two segments is kept once (the better measurement: ok before warning, measured before lower-bound DBH, then the narrower interval). Separate GNSS alignments disagree by a metre or more, and on a weak segment (residual several metres, e.g. under canopy) by more, so before merging **each segment is tied to the others by the trees they share**: the median offset of mutual nearest pairs with agreeing DBH, used only when at least 5 pairs agree to within 0.75 m. Then records closer than `--distance` (1.5 m) with agreeing DBH are merged. `merge_report.json` lists every shift and every merged pair with its distance, to check. `--no-tie` turns tying off (the merge distance then widens with the position uncertainty, up to 3 m).

## Field check

`field_sheet.csv` (from `fip georeference` or `fip merge`, or the app) is the form for checking the map on site. Walk to each waypoint, fill in `tape_dbh_cm` (DBH by tape, at your breast height) and `is_tree` (`yes`/`no`), then:

```bash
fip calibrate out/trees.csv field_sheet.csv      # or merged/trees_merged_wgs84.csv
```

It matches the sheet to the trees by `tree_id`, reports how many visited objects were not trees (the false-positive rate), and estimates DBH bias, RMSE, interval coverage and the `model_sd` to use ([calibrating](calibration.md)). Trees with a lower-bound DBH and reviewer-added trees are not used for the DBH statistics.
