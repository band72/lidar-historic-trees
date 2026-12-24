[← README](../README.md) · [Install](install.md) · [Quick start](quick-start.md) · [Web app](web-app.md) · [Command line](command-line.md) · **Input data** · [Outputs](outputs.md) · [Configuration](configuration.md) · [How it works](how-it-works.md) · [Calibration](calibration.md) · [Plugins](plugins.md) · [Troubleshooting](troubleshooting.md) · [Development](development.md)

# Input data

## Point cloud files

**LAS, LAZ and PLY are the primary formats.** LAS and LAZ (versions 1.0-1.4, any point format, compressed or not) are preferred, and the table in [section 2](quick-start.md#preferred-input-file) says why. PLY files can be binary or ASCII, with float or double coordinates, and with colours or other properties: only the x, y, z are used, and large georeferenced coordinates keep their full precision. Every format is covered by automated tests, and the same plot stored as LAS, LAZ and PLY gives identical results.

| Format | Extensions | Notes |
|---|---|---|
| PLY / PCD / XYZ | `.ply .pcd .xyz .xyzn .xyzrgb .pts` | Read with Open3D |
| LAS / LAZ | `.las .laz` | Reads **units and coordinate system from the header**, keeps the **ground classification**, drops noise points (classes 7/18), and can **crop while reading** to save memory. LAZ is supported in the installers and with the `las` extra. `-R chunk_size=N` sets the points read at a time (default 5 million) |
| NumPy | `.npy` | An `N × 3` (or wider) array |
| Text | `.txt .csv .asc` | The first three numeric columns are x, y, z. Header lines are skipped and the delimiter is detected automatically (force it with `-R delimiter=comma\|space\|tab\|semicolon`) |

**Several files / tiles:** pass several files (`fip inventory a.laz b.laz`) or a folder (`fip inventory tiles/`). They are merged into one plot, and must share the same units and coordinate system.

**Cropping:** `--crop xmin,ymin,xmax,ymax` (in the file's coordinates) processes only that box. For LAS/LAZ it's applied while reading, so a plot can be cut from a multi-gigabyte tile without loading the whole tile. In the app, use the *Crop* field.

**Existing ground classification:** if a LAS file has ground points (ASPRS class 2), they are used directly instead of re-running the ground filter (`--ground-source auto`, the default). Use `--ground-source csf` to always run CSF, or `classification` to insist on the file's classes.

**Coordinate system:** the CRS in the LAS header (WKT or GeoTIFF keys) is detected and passed to every output: `trees.prj`, GeoJSON, the segmented LAS and `run.json`. Override it, or set it for files without one, with `--crs EPSG:xxxx`. Files in longitude/latitude are refused with a message, because they need reprojecting to metres or feet first.

Requirements, in short (the full list is under [what makes a good input](quick-start.md#preferred-input-file)):
- **Units: metres or feet.** Tell the program which one your cloud uses ([below](#metres-and-feet)). Clouds in millimetres must be converted first.
- Stems visible from the ground up to at least 1.5 m, and one plot per file. Terrestrial, mobile (backpack/robot/handheld) and dense UAV scans work well. Typical airborne LiDAR is sparse on stems: the app's [airborne canopy screening and stem attempt](web-app.md#airborne-canopy-screening-and-stem-attempt) can try a center-guided tapered fit, but cannot replace missing trunk returns or field validation.
- Very large clouds (more than about 50 million points) are best cropped to the plot or processed in [tiles](command-line.md#large-clouds-tiles).

## Metres and feet

| Unit | Name in the program | Exactly |
|---|---|---|
| metre | `m` (default) | |
| international foot | `ft` | 0.3048 m |
| US survey foot | `us_ft` | 1200/3937 m. Many US State Plane systems use it; over large coordinate values it differs from `ft` |

- **Input:** detected automatically from LAS headers (`--units auto`, the default; files without units are assumed to be metres). Set it with `--units ft` / `us_ft` / `m`, or *Point cloud units* in the app. The cloud is converted to metres on reading, and all calculations run in metres.
- **Output:** exports use the same unit as the input by default, so a feet cloud gives feet CSV, DXF and GeoJSON with your **original coordinates**. Choose differently with `--output-units m`, per exporter with `-E dxf.units=m`, or with *Display & export units* in the app.
- **DBH:** shown in cm for metric output and in **inches** for feet. The CSV always has both `dbh_cm` and `dbh_in`, and a `length_unit` column says which unit the other lengths are in.
- **US breast height:** with `--units ft` or `us_ft`, breast height defaults to **4.5 ft** (1.37 m). `--breast-height` and `--model-sd` are then given in feet too, e.g. `--breast-height 4.5`.
- **Config files** (`-c`) always use metres.
- If a cloud's size suggests it's in feet but you didn't say so, the log warns you.

```bash
fip inventory stateplane.laz --units us_ft -o out            # outputs in US survey feet, DBH in inches
fip inventory plot_ft.las --units ft --output-units m -o out # read feet, write metres
```

## ROS bags (ROS1 `.bag`, ROS2 folder, `.db3`, `.mcap`)

The `rosbag` reader collects `sensor_msgs/PointCloud2` messages from one topic. You don't need a ROS installation. What matters is **which frame the clouds are in**:

| Your bag contains | What to do |
|---|---|
| A registered/mapped cloud topic (e.g. `/cloud_registered` from FAST-LIO, a `/map` topic) | `-R topic=/cloud_registered` |
| Raw scans in the sensor frame, **plus** `/tf` from SLAM/odometry | `-R topic=/os_cloud_node/points -R target_frame=map`. Each scan is transformed with the pose at its timestamp |
| Raw scans with no poses (or only GNSS/INS, which is usually too coarse for DBH) | Register them with lidar odometry first. The included script does this with KISS-ICP: `pip install kiss-icp`, then `python scripts/register_rosbag_kiss_icp.py run.bag --topic /os_cloud_node/points --start 0 --duration 120 -o segment.laz`, then `fip inventory segment.laz` (step by step below). It removes motion blur using per-point times, drops no-return pixels and levels the cloud with the lidar's IMU. Coordinates are local (origin at the first scan); keep segments to a few minutes, since odometry drifts slowly. Stacking raw scans without poses smears the trees, so the reader refuses with an explanation |
| A static scanner | `-R allow_sensor_frame=true` |

Other rosbag options:

| Option | Meaning |
|---|---|
| `every_nth` | Use only every n-th message |
| `max_messages` | Stop after this many messages |
| `min_range` / `max_range` | Distance filter in the sensor frame |
| `voxel_size` | De-duplication grid for the accumulated cloud (default 1 cm) |
| `tf_tolerance` | Seconds a scan may lie outside the `/tf` time range |

If the bag has a single PointCloud2 topic, the reader uses it automatically. Otherwise the error message lists the topics available.

<details>
<summary><b>Step by step on Ubuntu: install from source, stitch a ROS bag with KISS-ICP, and measure it</b></summary>

<br>

The KISS-ICP script ships with the source code, not with the Windows/Linux installers, so this uses a Python install from GitHub. Tested on Ubuntu 24.04 with Python 3.12; Ubuntu 22.04 (Python 3.10) works the same way.

**1. System packages**

```bash
sudo apt update
sudo apt install git python3-venv python3-dev build-essential libegl1 libgl1 libgomp1
```

**2. Download the code**

```bash
git clone https://github.com/band72/lidar-historic-trees.git
cd lidar-historic-trees
```

**3. Install into a Python environment**

```bash
python3 -m venv .venv
source .venv/bin/activate
pip install --upgrade pip cmake                    # Ubuntu 22.04's own CMake (3.22) is too old
pip install -e ".[app,las]" rosbags kiss-icp      # builds the C++ clustering extension; a few minutes
fip self-test                                      # should end with "self-test passed"
```

`app` adds the web app and DXF export, `las` LAS/LAZ files, `rosbags` ROS1/ROS2 bags (no ROS installation needed), `kiss-icp` the lidar odometry. In every new terminal, run `source .venv/bin/activate` in this folder first.

**4. Look inside the bag**

You need the name of the lidar's `sensor_msgs/PointCloud2` topic, and of its IMU topic if it has one (used to level the cloud):

```bash
python -c "
import sys; from pathlib import Path; from rosbags.highlevel import AnyReader
with AnyReader([Path(sys.argv[1])]) as r:
    print(f'{(r.end_time - r.start_time) / 1e9:.0f} s')
    for c in r.connections: print(c.topic, c.msgtype, c.msgcount)
" drive.bag
```

For an Ouster, these are usually `/os_cloud_node/points` and `/os_cloud_node/imu`.

**5. Stitch a segment into one point cloud**

```bash
python scripts/register_rosbag_kiss_icp.py drive.bag \
    --topic /os_cloud_node/points --imu-topic /os_cloud_node/imu \
    --start 0 --duration 120 -o out/segment_0-120s.laz
```

It writes `out/segment_0-120s.laz` and `out/segment_0-120s_trajectory.csv` (the scanner's path, for georeferencing). On the test drive (Ouster 64 at 10 Hz, from a vehicle), 10 s of bag took 11 s; a 120 s segment holds about 45 M points (135 MB).

| Option | Default | Meaning |
|---|---|---|
| `--topic` | `/os_cloud_node/points` | The lidar's PointCloud2 topic |
| `--imu-topic` | `/os_cloud_node/imu` | IMU in (or aligned with) the lidar frame, to level the cloud (z up) |
| `--start`, `--duration` | `0`, `120` | Seconds from the start of the bag, and how many to process |
| `--min-range` | `1.5` | Drop returns closer than this (m): the vehicle, the operator |
| `--max-range` | `80` | Returns used for the odometry (m) |
| `--keep-range` | `25` | Returns kept in the output cloud (m) |
| `--voxel` | `0.01` | De-duplication grid of the output (m) |

KISS-ICP drifts slowly over long runs, so keep segments to a few minutes. For a long drive, process consecutive segments (`--start 0`, `120`, `240`, ...), then measure each and merge them (step 7).

**6. Find and measure the trees**

```bash
fip inventory out/segment_0-120s.laz -o out/inventory_0-120s \
    --profile "Roadside / Farmstead" -e csv -e dxf -e geojson
```

Or open the web app with `fip app`, choose the LAZ file, and run it from there.

**7. Optional: latitude/longitude and one map for the whole drive**

If the bag also recorded GNSS (`sensor_msgs/NavSatFix`), `fip drive out/ -g drive.bag -o out/drive` does steps 6 and 7 for every segment in the folder in one go. By hand: georeference each segment with its trajectory, then merge the segments:

```bash
fip georeference out/inventory_0-120s/trees.csv -t out/segment_0-120s_trajectory.csv -g drive.bag
fip merge out/inventory_*/ -o out/merged       # trees_merged.gpx, field_sheet.csv, trees.dxf (UTM), ...
```

</details>
