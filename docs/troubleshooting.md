[← README](../README.md) · [Install](install.md) · [Quick start](quick-start.md) · [Web app](web-app.md) · [Command line](command-line.md) · [Input data](input-data.md) · [Outputs](outputs.md) · [Configuration](configuration.md) · [How it works](how-it-works.md) · [Calibration](calibration.md) · [Plugins](plugins.md) · **Troubleshooting** · [Development](development.md)

# Troubleshooting

| Problem | Fix |
|---|---|
| **No trees found** | The height slice must contain breast height. Lower `segment.min_z` for short trees. Check that the cloud is in metres. Look at `fip.log` for the stage that found nothing |
| **Neighbouring trees merged into one** | Keep *Merged trees* on and lower the stem gap; lower `k` or `beta` |
| **One tree split into several** | Raise `k` or `beta` |
| **Many `failed` trees: "only N points in the breast-height band"** | Sparse stems: widen the band (`band_half_width`) or lower `min_band_points` |
| **Airborne stem pass rejects every candidate** | In the app, choose *Airborne canopy screening + DBH attempt* and **Drone (UAV)**. A saved relaxed profile can enable `full_height_taper` and loosen the stem checks. The full-height fit can use returns across 1–4 m when the breast-height band is sparse. Check `dbh_method` and `message`; warning fits may be unreliable, and no setting can recover trunk detail absent from the cloud |
| **Nearly every tree is a `warning` and the median DBH is over 1 m** | The scan has no usable trunks (typically sparse airborne LiDAR), so crowns or clutter were fitted as stems. Use the *Airborne canopy screening + DBH attempt* workflow ([details](web-app.md#airborne-canopy-screening-and-stem-attempt)), or check that the cloud shows stems at breast height |
| **Many `warning: low arc coverage`** | The stems were scanned from one side (less than 60 % of the circumference). Their intervals are already widened for this, but strongly oval stems can still be off by more: see [Stems that are only partly visible](how-it-works.md#stems-that-are-only-partly-visible). Scan from more positions |
| **Half the trunk is missing in the scan** | It is measured, flagged `warning` and given a wider interval. If the scanner moved, `--complete-partial` can complete it from other heights; see [Stems that are only partly visible](how-it-works.md#stems-that-are-only-partly-visible) |
| **Results are off by about 3.3×** | The cloud is in feet: use `--units ft` (or `us_ft`), or set *Point cloud units* in the app |
| **Real trees rejected as "not trunk-like: only N points per m²"** | Your scanner is sparser than the default assumes: lower `fit.min_surface_density` (app: *Trunk check*), e.g. to 150. Plain trunks of 30 cm or more are already kept as warnings (`fit.sparse_trunk_min_dbh`) |
| **Many "trees" that are shrubs, posts or walls** | Keep the trunk check on (default). Set a *Minimum DBH* if your inventory has one. Exclude the remaining few in the app (*Exclude from the results*); raise `min_surface_density` or `min_stem_dominance` if many get through |
| **DBH consistently too small or too large** | Check the ground (`refine_tolerance`), check `breast_height`, and run [calibration](calibration.md) |
| **ROS bag: "scans are in sensor frame(s)"** | See the [ROS bag table](input-data.md#ros-bags-ros1-bag-ros2-folder-db3-mcap): use a registered topic, or `target_frame` |
| **ROS bag: "several PointCloud2 topics"** | Choose one with `-R topic=/name` |
| **"vertical extent is only … m"** | The file has no stems, or isn't in metres |
| **Web app doesn't open** | Open `http://localhost:8501` yourself (the console shows the actual port). Use `fip app --port 8600` if a firewall blocks the default |
| **Windows: SmartScreen warning** | The installer is unsigned: *More info → Run anyway* |
| **Linux: "glibc … is too old"** | Use Ubuntu 22.04+ / Debian 12+, or [install from source](install.md#from-source-for-development-or-the-latest-code) |
| **"coordinates are longitude/latitude"** | Reproject the file to a projected CRS (e.g. UTM) with PDAL or LAStools first |
| **"N M points need about X GB of memory, but only Y GB is available"**, or the app/run simply stops (the system killed it) | The pipeline needs about 220 bytes per point at its peak (a 2-minute vehicle segment: about 10 GB). Process fewer files at once, cut out the plot with `--crop` (LAS/LAZ are cropped while reading), or use `--tile` on the command line ([tiles](command-line.md#large-clouds-tiles)); closing other programs frees memory too. `--no-memory-check` runs anyway |
| **"N files … each have their own coordinates starting at (0, 0) and no coordinate system"** | They are separate SLAM/KISS-ICP runs (e.g. the segments of one drive), each in its own frame: loaded together they stack different places on top of each other. Use the app's *Whole drive* panel or [`fip drive`](command-line.md#fip-drive), which measures each segment on its own and merges them. If they really share one frame, add `--same-frame` |
| **Tiles: "different coordinate systems / units"** | Tiles from different projects can't be merged; process them separately |
| **Anything else** | Run `fip self-test`, and check `fip.log` or the app's **Log** tab (each run starts with a `segmentation settings:` line showing the height slice, `k`, `beta` and any changed ground or fit settings). When reporting a problem, include the log |
