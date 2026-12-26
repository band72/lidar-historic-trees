[← README](../README.md) · [Install](install.md) · [Quick start](quick-start.md) · **Web app** · [Command line](command-line.md) · [Input data](input-data.md) · [Outputs](outputs.md) · [Configuration](configuration.md) · [How it works](how-it-works.md) · [Calibration](calibration.md) · [Plugins](plugins.md) · [Troubleshooting](troubleshooting.md) · [Development](development.md)

# Using the web app

Start it from the menu, or with `fip` or `fip app`. It runs locally at `http://localhost:8501` and opens in your browser. Your data never leaves your computer.

The sidebar has three steps.

## Step 1 · Point cloud

Choose **Display & export units** at the top: *same as cloud*, *m / cm*, *ft / in* or *US ft / in*. This sets the units of the map, the table, the charts and every download. In feet mode, the breast-height slider is in feet (default 4.5 ft).

- **Demo plot**: a synthetic plot. Choose the number of trees and a random seed.
- **Choose file**: a file chooser for this computer's disk. Open folders from the list (⬆ goes up a level), or type or paste a path into *Folder*. Then pick a point cloud file (📄, any [supported format](input-data.md), shown with its size), a ROS2 bag folder (🎒), or **Use all … files in this folder** to merge a folder of tiles. The file is read in place, so this is the way to open large files. The chooser starts in the folder you used last time. For ROS bags, a *ROS bag options* panel appears, with topic, target frame, every n-th message and more.
- **Upload**: drag a file into the browser, up to 4 GB.
- **Point cloud units** (for files): metres, feet or US survey feet.

## Site profile and scanner

Two dropdowns above *2 · Find trees* set the ground, segmentation and fit settings:

- **Site profile**: tree criteria for a kind of site.
- **Scanner**: what depends on the instrument, chiefly how densely a trunk surface must be sampled. A site profile never sets that density itself; it may scale the scanner's (*Large DBH Trees* halves it), so a profile means the same on any scanner.

Choosing either moves the sliders, so you can still adjust any of them. Under the dropdowns:

- the profile's evidence: ✓ checked on real data, ◐ partly checked, ⚠ untested, or ★ saved by you;
- **What this profile changes**, every setting it sets, including those without a slider;
- when you have moved sliders, how many settings differ, and **↺ Reset** to go back to the profile.

Ground and segmentation changes apply when you press **Run tree extraction**; fit changes apply at once. The command line takes the same profiles: `fip inventory INPUT --profile "Roadside / Farmstead" --scanner vehicle`. Settings come from the defaults, then the scanner, then the site profile, then a `-c` file, then command-line options.

| Site profile | For | What it changes | Evidence |
|---|---|---|---|
| Default | Mixed sites | Nothing | ✓ The whole 2022-03-08 drive (six segments), reviewed in side views |
| Roadside / Farmstead | Trees along roads, yards and farm buildings, scanned from a vehicle | Lean up to 30° | ✓ Segment 360-480 s: the lean limit added 3 real trees (two leaning trunks, a multi-stem tree) and lost one doubtful 80 cm fit |
| Shrubs | Trees among dense shrubs and saplings | Stricter trunk check; objects must reach 1.2 m above breast height (2.5 m); short objects with a large "DBH" are **rejected**; minimum DBH 7.5 cm | ⚠ Untested (the 2.5 m keeps the 2.7-2.8 m ornamental trees of the test drive) |
| Isolated Trees | Parks, open ground, fence lines; trees scanned in passing | Smaller clusters (k 100); lean up to 30° | ✓ Segment 360-480 s, each change alone: k 100 added 10 trees (of 8 reviewed, 7 clear trees and a stem in a bush) and lost 2; the lean limit as above. *Completing partly seen stems* (+1/-2) was dropped |
| Clear Forest | Open understory, many straight stems close together | Stems split at a 10 cm gap; ground rigidness 2 | ⚠ Untested: no forest segment yet |
| Tall Wide Trees | Tall trees with wide crowns | Trunk checked up to 3.5 m; DBH up to 2 m; trunk density × 2/3 | ◐ Its 1 m ground cloth was tested alone (+4/-5, one real tree lost) and dropped; the rest untested |
| Large DBH Trees | Big old and heritage trees | DBH up to 3 m; 30 cm stem gap; 6 % non-roundness; lean up to 30°; trunk density × 0.5; short objects **rejected**; minimum DBH 20 cm | ✓ Segment 360-480 s: kept 83 of the 88 trees of 20 cm or more; of its 8 additions 5 were real trees, 1 a shrub (now rejected), 2 poles fitted with large circles (flagged) |
| Veteran / 59 in+ Historic | Ancient and hollow veteran trees (1.5 m DBH and up) | DBH up to 4 m; minimum DBH 1 m; 35 cm stem gap; 8 % non-roundness; lean up to 30°; hollow interiors allowed (35 %); local ground correction on; trunk density × 0.5; short objects **rejected** | ⚠ Untested: reasoned values |

| Scanner | Changes | Evidence |
|---|---|---|
| Vehicle (mobile lidar) | Nothing (600 points/m² on the trunk) | ✓ The test drive |
| Backpack / handheld | *Complete partly seen stems* on (the operator walks around trees); 300 points/m² on the trunk (a SLAM map is sparser than a vehicle scan) | ◐ One backpack map: at 600 points/m² no tree was measured, 300 gave 33 fits, 150 added large, poorly supported ones; no field DBH yet |
| Tripod (terrestrial) | 300 points/m² (distant trunks are sparse) | ⚠ Untested |
| Drone (UAV) | 150 points/m² | ⚠ Untested |

None of the profiles changes the segmentation's cluster size beyond *Isolated Trees*' smaller clusters: coarser clusters merged neighbouring trees on the test drive and lost half of them.

## Airborne canopy screening and stem attempt

In the app, choose **Airborne canopy screening + DBH attempt** under *Find trees*. The canopy pass first segments candidates in the selected height range (default 5–30 m). For each candidate, it estimates a horizontal center from the highest 2 % of returns. A separate stem pass segments returns from 1–4 m above ground; canopy-height returns are excluded from the DBH fit. A canopy center within 2 m of a low-height stem cluster seeds the full-height tapered fit when that fit is switched on (`full_height_taper`, for example through the profile below); the normal breast-height fit does not use it. The lower returns refine the center and estimate the radius at breast height. A distant canopy peak is not forced onto a stem cluster. Canopy and stem candidate IDs are independent and are not guaranteed to correspond one-to-one.

**Package.** The page's ZIP download and **Save all deliverables to a folder** hold the same files:

| File | Contents |
|---|---|
| `canopy_candidates.csv`, `stem_calculations.csv` | The two result tables. Each crown has a `dbh_estimate` with its range, [worked out from height and crown width](how-it-works.md#no-trunk-found-use-the-canopy), not measured; `height_cut_off` marks crowns that reach the top of the selected height range and may be taller |
| `canopy_candidates.dxf` | A numbered cross per crown with its estimated DBH, as a flat plan at elevation 0 (the canopy pass keeps no ground elevation) |
| `stems.dxf` | DBH circles at breast height, on the same layers as `trees.dxf` ([layers](outputs.md#treesdxf-cad-drawing-metres-or-feet)) |
| `run_summary.json`, `inventory.yaml` | Summary and settings of the run |

A drawing with nothing in it is left out. The numbers in the two drawings are independent, like the candidate IDs.

The user-saved **Airborne (relaxed stems)** profile in this installation enables the full-height taper fit, raises the maximum stem radius and tilt, lowers the assumed point density, and disables the trunk screen. This is an experimental recovery mode: it may produce estimates when the breast-height band is sparse, but can also fit branches or clutter. Review warning fits carefully; they are candidates for inspection, not validated DBH. On one exploratory USGS airborne crop, 9 of 11 stem candidates received estimates, all with warnings and weak trunk-surface support. That single crop is not an accuracy benchmark. Typical airborne LiDAR may still lack enough trunk returns for reliable DBH.

**Automatic hint.** If you run the normal stem inventory on such data, the program notices: when more than 90 % of at least five fitted trees carry warnings and their median DBH is over 1 m, the app shows a warning (and `fip inventory` logs one) suggesting this workflow, with a button **Switch to airborne canopy screening** that selects it in the sidebar; then press **Run tree extraction**. The airborne page shows the same warning when its own stem pass measured crowns instead of trunks. That pattern means crowns or clutter were fitted as stems, so the saved results carry the caveat too: `run.json` lists it under `warnings`, and every fitted tree's `message` in the CSV says *possible crown/clutter fit*.

**Pole and shrub checks** (sidebar, under *3 · Fit stems*): a bare column seen to 4 m or more with almost nothing around it (`pole_*`), and an object under 3.6 m with a DBH of 30 cm or more (`short_*`), can each be **flagged** for review (default), **rejected**, or switched **off**. For a pine stand, set the bare-column check to flag or off: a vehicle lidar cannot tell a pole from a tall trunk whose crown is above its view.

**Import a profile** (sidebar, under *Scanner*) reads a profile file exported from the [browser simulation](../simulation/README.md) or from another installation (*Settings* tab, *Export profile*). It is checked, saved among your profiles and applied; a profile of the same name is replaced and kept as `.json.bak`. A value outside a slider's range is moved to its end, and the message says so. Settings without a slider apply too.

**Posts and walls** (sidebar, *Trunk check*): lamp, sign and signal posts and pieces of house walls are rejected. A post is a bare shaft under 20 cm that ends abruptly where the scanner saw higher around it. *Breast height from the ground around the trunk* ignores points on the root flare.

**Your own profiles.** In the **Settings** tab, *Save as profile* stores the settings that differ from the defaults (not breast height, confidence or the calibrated uncertainty) under a name. It appears in the *Site profile* list and works with `--profile NAME`. Saved profiles live in the app's settings folder (`~/.config/lidar-tree-inventory/profiles` on Linux, `%APPDATA%\LiDARTreeInventory\profiles` on Windows) and can be deleted there or in the Settings tab.

## Step 2 · Find trees

These are the slow steps. Adjust the settings, then press **Run tree extraction**.

| Setting | What it does | When to change it |
|---|---|---|
| Cloth resolution | Grid of the ground filter (CSF) | Larger on rough terrain with gaps; smaller for fine micro-relief |
| Ground class threshold | How close to the cloth a point must be to count as ground | Rarely |
| Ground refinement tolerance | Points this far above the local terrain are not ground. This removes stem bases from the terrain model | Raise it on very rough ground |
| Rigidness | 1 = steep terrain, 3 = flat | Steep slopes → 1 |
| Neighbours k | Clustering neighbourhood | Trees merged → lower; trees split into pieces → higher |
| Density β | Cluster merging | Higher → fewer, larger clusters |
| Voxel size | Downsampling for clustering only; fitting always uses all points | Very dense clouds → larger |
| Height slice | Height range above ground used to find trees; must contain breast height | Dense undergrowth → raise the lower bound |
| Min points per tree | Smaller clusters are ignored | Sparse scans → lower |

## Step 3 · Fit stems (live)

These sliders update every result instantly.

| Setting | Default | Meaning |
|---|---|---|
| Breast height | 1.3 m | Height of the DBH measurement (1.37 m = 4.5 ft in the US) |
| Band half-width | 0.25 m | Points within breast height ± this are used for the fit |
| Confidence level | 0.95 | Coverage of the reported interval |
| CI method | analytic | *analytic* is instant; *bootstrap* is slower and makes fewer assumptions ([details](how-it-works.md)) |
| Systematic uncertainty | 0.5 cm | Error the scan itself can't reveal. **Calibrate it** with field data ([section 9](calibration.md)) |
| Fitting details | | Inlier tolerance, robust kernel scale, max DBH, max stem tilt, RANSAC iterations, bootstrap resamples |
| Quality flags | | Thresholds that turn a tree's status into *warning* (arc coverage default 40 %), and the assumed *stem non-roundness* that widens the interval of partly seen stems |
| Partly seen stems | canopy on, completion off | *Use the canopy when no trunk is found*: a rejected object under a tree crown becomes a low-probability tree with only a rough DBH estimated from its crown ([details](how-it-works.md#no-trunk-found-use-the-canopy)). *Complete partly seen stems*: measure stems seen over less than 60 % over a taller window so other heights complete the circle |
| Limb removal (rain) | off, 65° | *Retry rejected clusters without their limbs*: a second try for clusters the fit rejected. *Limb cutoff angle*: flatter limbs are removed; a warning appears when the angle would also remove leaning trunks ([details](how-it-works.md#limb-removal-for-rejected-clusters)) |
| Merged trees | on, 15 cm | Splits clusters that contain several stems, which recovers trees the segmentation merged |

## The main area

- **Summary**: trees fitted, mean DBH, basal area per hectare, and the median CI width. For the demo plot it also shows the RMSE and CI coverage against the true values.
- **🚗 Whole drive: several segments into one map** (at the top, usable before any run): for a drive stitched in segments. Choose the folder holding the segment files (each with its `<name>_trajectory.csv`) and the drive's GNSS file; every segment is measured with the sidebar's current settings, given latitude and longitude, and merged into one map, shown on satellite imagery with the GPX, field sheet and CSV to download. It is the app form of [`fip drive`](command-line.md#fip-drive). Segments must not be opened together as one cloud: each has its own coordinates.
- **💾 Save results to a folder**: choose an output folder (it starts next to your input file), a name for the run's subfolder (default `<file>_inventory`) and the formats, then press **Save results**. This writes CSV, DXF, GeoJSON, the segmented points, `run.json` and, when the CRS is known, `trees.prj`. It is the same set of files `fip inventory` writes.
- **Map**: tree positions sized by DBH. Status is shown by color, shape and label together (solid circle: a measured tree; white circle with a grey outline: canopy only, no trunk measured; ◇ check: pole or shrub?; ✖ failed; ⊘ excluded; ✚ added by reviewer). The color of a measured tree is its confidence: **green** passed all checks, **black** is a warning that looks moderately or more like a trunk, **grey** is a warning that looks little like one. The weaker of two signs decides: how much of the trunk's outline was seen, and how many breast-height points lie on it. It is a guide to what to review first, not a measured probability. Hover for details, and click a tree to select it. **Symbol size on the map (%)** above the map makes all symbols smaller or larger (25 to 400 %), also on the satellite map; it changes the view only, never the exports. Below it, **🌍 Georeference** puts the trees on a satellite map and gives the GPX, GeoJSON, CSV and [field sheet](command-line.md#field-check) for the field (see [`fip georeference`](command-line.md#fip-georeference)).
- Below the map is a **DBH chart**: every tree's DBH with its confidence interval.
- **Tree detail**: the breast-height slice with the fitted circle and the CI circles, and a 3D view of the tree with the fitted cylinder. For a measured tree: **Exclude this tree** (with a reason). For a rejected cluster that is a real tree: **✚ This is a tree** (with a reason); it becomes `added`, a position without a DBH, in the map, CSV, GeoJSON, GPX and DXF (a cross on layer `FIP_ADDED`), and **Not a tree after all** undoes it. Both are saved in `exclusions.json` and reapplied by position.
- **Table & export**: **Exclude from the results (reviewer)** lists trees you choose to leave out, such as a shrub or structure that passed the checks (or use **Exclude this tree** in *Tree detail*, with an optional reason). Excluded trees stay in the CSV with status `excluded` and an `exclusion_reason`, are left out of totals, the map, DXF and GeoJSON, and are listed in `run.json`. Saving results also writes `exclusions.json`. Load it again under **Reuse a saved review** (or pass `--exclusions` on the command line) to exclude the same trees in a later run: trees are matched by stem position, within 30 cm, so this works after changing settings. Below it, a filterable table with download buttons for every exporter (CSV, DXF and any plugins). Each exporter's options are shown above its button.
- **Calibration**: upload field measurements to estimate the systematic uncertainty, then apply it with one click.
- **Settings**: every setting of the current extraction as a YAML file. Save it next to your results, or download it, to repeat the run or to use it from the command line (`fip inventory INPUT -c inventory.yaml`).
- **Log**: the application log, which you can filter to warnings or errors.
