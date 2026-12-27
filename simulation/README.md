# Tree trunk rover simulation

Open [index.html](index.html) in a browser (double-click it; no server or internet needed). A rover
drives through a forest, a park and a city street while a drone flies above the canopy. Both scan the
scene with a simulated LiDAR, and the trunk detection of this repository runs on the points they
collect. The simulation starts by itself and moves on to the next area when it is done.

It needs a graphics card with WebGL 2. Lower "Number of trees" and "Pulses per second" on a slow computer.

## Controls

| Where | What |
|---|---|
| Top | Area, camera (follow rover, rover eye, drone, overview, free) and view: world, no leaves, points, or the groups the clustering made |
| Left, *Detection* | The settings of `config/inventory.yaml`. A change is applied to the points already collected. The tooltip shows the setting's name in the file |
| Left, *Optimize for environment* | Applies the preset that did best on simulated scans of the area shown: Sparse scan for the forest, the default for the park, Strict for the city. It stops the tour |
| Left, *World and vehicles* | Trees, species, leaf density, hills; rover size, wheels, mast, colour, route; scanner beams, range, noise, position drift; drone height, speed, swath |
| Right | Trees found, false trunks, diameter error against the true trunks, and every trunk with the reason it was flagged or rejected. Click one to fly to it |
| Bottom | Pause, restart, speed, and the tour of all areas (it stops when you change a detection setting after a scan) |

Drag to turn the view, scroll to zoom, press space to pause.

## Using the settings in the main program

Under *Settings profile*, enter a name and press **Export profile**. The JSON file holds the detection
settings you changed, in the format of the program's own profiles. Then either

- in the web app, open **Import a profile** in the sidebar and choose the file. It is applied, and it stays
  in the *Site profile* list, marked as untested on real data; or
- on the command line, name the file: `fip inventory cloud.laz --profile my-profile.json`.

Importing a profile of the same name replaces the old one, which is kept as a `.json.bak` file. **Import profile** here reads
such files too, including ones saved in the app. Breast height, confidence level, systematic uncertainty and
DBH offset are not part of a profile: they belong to your organisation's standard and your scanner's
calibration, so set them in the program.

**Copy as YAML** copies every changed detection setting, for `fip inventory cloud.laz -c my_settings.yaml`.

Settings tuned here are a starting point. Real scans have other noise, occlusion and vegetation, so check
them on a real cloud before relying on them.

## How it relates to the Python code

`src/detector.js` is a translation of the pipeline: cloth ground filter, ground refinement, heights, 1–4 m
slice, Quickshift++, splitting of merged stems, circle and cylinder fit, trunk, roof, post, wall and pole checks,
ground level around the trunk, confidence interval, removal of duplicates. `tests/inventory/test_rover_simulation.py` runs both on the
same clouds and compares the trees.

Known differences:

- RANSAC uses another random generator and scores at most 3,000 points per trunk, so diameters can differ
  by a few millimetres, and a tree close to a threshold can get another status.
- Canopy heights (above 4.5 m) come from a 0.2 m grid of the terrain. Heights in the slice are exact.
- Very large clouds use at most 4 million ground points.
- Not included: `pca_seed_filter`, the bootstrap interval, canopy centre hints, and ground classes from LAS files.

The scanner traces every pulse against the trunks, branches, leaf cards, ground and street objects. The true
diameter is read from the same trunk shape 1.3 m above the ground at its foot.

## A simulated scan with known trunks

```bash
python simulation/build.py --export-cloud park.npy --area park
fip inventory park.npy -o park_out
fip calibrate park_out/trees.csv park_truth.csv
```

This scans an area with the page's own world and scanner, without a browser (it needs Node.js), and writes the
points (`.npy`, `.las` or `.laz`, in metres) and `park_truth.csv` with the true position and diameter of every trunk.
`--set trees=40` changes a scene or scanner setting, by its name in `src/main.js`. The same settings give the same
file. Use it to test the program, not to calibrate a real scanner: only taped trees can do that.

## Changing it

Edit the files in `src/`, then rebuild the single page:

```bash
python simulation/build.py
```

| File | Contents |
|---|---|
| `src/detector.js` | Trunk detection (runs in a worker; also loads in Node) |
| `src/lidar.js` | LiDAR simulation (runs in workers) |
| `src/trees.js`, `src/world.js` | Tree models, the three areas, vehicles, routes |
| `src/main.js`, `src/style.css`, `src/template.html` | Page, settings, results |
| `vendor/` | three.js r169 (MIT license) |
