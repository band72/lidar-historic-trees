<div align="center">
  <h1>LiDAR Tree Inventory</h1>
  <p><b>Find trees in LiDAR point clouds, fit each stem, and measure DBH with a confidence interval.</b></p>
  <p>
    <a href="docs/install.md"><img src="https://img.shields.io/badge/Windows-0078D6?logo=windows&logoColor=white" /></a>
    <a href="docs/install.md"><img src="https://img.shields.io/badge/Linux-FCC624?logo=linux&logoColor=black" /></a>
    <a href="https://github.com/band72/lidar-historic-trees/actions/workflows/ci.yml"><img src="https://github.com/band72/lidar-historic-trees/actions/workflows/ci.yml/badge.svg" /></a>
    <a href="LICENSE"><img src="https://img.shields.io/badge/License-MIT-blue.svg?style=flat-square" /></a>
  </p>
  <a href="simulation/README.md"><img src="simulation/preview.webp" width="800" alt="Animation of the simulation: a rover and a drone scan a forest, a park and a city street, and the trunks found are labelled with their diameters"/></a>
  <p>The <a href="simulation/README.md">browser simulation</a>: a rover and a drone scan a forest, a park and a city street, and the same algorithm finds the trunks. Download <a href="simulation/index.html">simulation/index.html</a> and open it in a browser to run it.</p>
</div>

LiDAR Tree Inventory turns a point cloud of a forest plot into a tree list. For every tree it reports:

- position (x, y) and the **real-world elevation** of the ground and of the breast-height plane
- **DBH** (diameter at breast height) with a **confidence interval** (95 % by default) and a standard error
- quality flags that say when to distrust a measurement: one-sided scans, clutter, wide intervals
- basal area, plus any extra measurements added through plugins

Results can be explored in an interactive web app and exported as **CSV** (spreadsheets), **DXF** (CAD: DBH circles at true elevation), **GeoJSON** (GIS points or DBH circles) and a **segmented LAS/LAZ** point cloud. It reads PLY, PCD, LAS/LAZ (with units, CRS and ground classes from the header), text, NumPy and ROS bags.

It builds on the ICRA 2024 research code [PRBonn/forest_inventory_pipeline](https://github.com/PRBonn/forest_inventory_pipeline) (see [Citation](#citation)).

---

## How it finds a trunk

Eight sketches, from raw points to a measured trunk. To move the rain slider yourself, download [finding-the-trunk.html](docs/sketches/finding-the-trunk.html) and open it in a browser.

![A tree made of scan points with raindrops on it; limbs flatter than the cutoff angle of 65 degrees are greyed out](docs/sketches/1-rain.png)

![Three sketches: flatten the ground, keep only 1 to 4 m, group points into objects](docs/sketches/2-isolate.png)

![Three sketches: fit the circle, start from the right ground, say how much of the trunk was seen](docs/sketches/3-measure.png)

![Six sketches: filled shrubs, posts under a flat roof, lamp posts that just stop, walls that keep going, bare columns, broken shafts](docs/sketches/4-reject.png)

![Bars: at a 65 degree cutoff the rain filter removes 80 % of 30 degree limb points, 72 % at 45, 41 % at 60, and 2 % of a trunk leaning 20 degrees](docs/sketches/5-second-try.png)

The second try is off by default: [turn on limb removal](docs/how-it-works.md#limb-removal-for-rejected-clusters).

![Four tree plans from above: limbs turn 180, 144, 137.5 degrees or grow in opposite pairs](docs/sketches/6-limbs.png)

Limb directions are an idea, not a feature of the program.

![Real scan points of three rejected trunks, 96, 65 and 55 cm across, from the side and from above](docs/sketches/7-found.png)

These trunks were judged by eye from their points, not measured in the field.

![A low crown between the scanner and the trunk, so no point ever hits the trunk](docs/sketches/8-limits.png)

## Quick start

Install from the [latest release](https://github.com/band72/lidar-historic-trees/releases/latest) (Windows installer, Linux archive) or from source: see [Install](docs/install.md). No data yet? The demo plot is a synthetic forest with known DBH, so you can see how accurate the results and intervals are:

```bash
fip                                        # the web app: keep "Demo plot", press "Run tree extraction"
fip demo-data demo/plot.ply                # or from the command line
fip inventory demo/plot.ply -o results     # writes results/trees.csv, trees.dxf and fip.log
fip inventory /data/plot.laz -o results    # your own data: a LAS/LAZ file in a projected CRS is preferred
```

Open `results/trees.csv` in a spreadsheet, or `results/trees.dxf` in a CAD program. For real plots, follow the [recommended workflow](docs/quick-start.md#recommended-workflow).

## What is implemented

| Step | What the program does |
|---|---|
| Read | PLY, PCD, LAS/LAZ, text, NumPy and ROS bags; metres and feet; large LAS/LAZ files in overlapping tiles |
| Ground | Cloth simulation filter or the file's own ground class, then heights above the terrain |
| Find trees | Quickshift++ clustering of the slice 1–4 m above ground; merged stems are split |
| Measure | Robust circle and leaning-cylinder fit at breast height, 1.3 m above the ground around the trunk |
| Check | Shrubs, foliage, lamp and sign posts, pieces of walls, and posts under roofs are rejected with a reason; possible poles and doubtful fits are flagged for review |
| Uncertainty | Confidence interval for every DBH, wider for stems seen from one side; `fip calibrate` compares with tape measurements |
| Review | Web app with map, side views, exclusions, additions, and undo of a rejection ("This is a tree") |
| Export | CSV, DXF, GeoJSON, segmented LAS/LAZ, and `run.json` with every setting used |
| Profiles | Built-in site and scanner profiles; your own can be saved, exported and imported, in the app and on the command line |
| Simulation | Rover and drone in a 3D forest, park and city, to tune the settings and export them as a profile |
| Extend | Plugins for readers, exporters and per-tree metrics |

**What has been checked.** The tree checks and the defaults were developed on one real vehicle drive in north Florida (11 minutes, six segments) and on synthetic and simulated scans with known diameters. **There are no tape measurements of real trees yet**, so the accuracy on real trunks is not established: measure some trees by hand and use [calibration](docs/calibration.md) before relying on the DBH values. The airborne mode is experimental.

## Data

**Tree detection compared with the original 2024 program**, with its published settings, on nine simulated scans with 539 known trunks:

| Area | Found, 2024 | Found, now | False, 2024 | False, now |
|---|---|---|---|---|
| Forest (345 trunks) | 266 (77 %) | **327 (95 %)** | 30 | **0** |
| Park (114) | 99 (87 %) | **113 (99 %)** | 63 | **2** |
| City (80) | 69 (86 %) | **79 (99 %)** | 35 | **6** |
| **All (539)** | 434 (81 %) | **519 (96 %)** | 128 | **8** |

- **The 2024 program with a finer grid** (5 cm instead of its published 15 cm) finds 532 trunks, more than this program, but lists 576 false ones. The lasting gain is a clean list, not more trunks.
- **Diameter error (RMSE):** 0.64 cm, down from 5.56 cm (5.05 cm with the finer grid).
- **Confidence intervals:** the 95 % interval held the true diameter for 93 % of the trunks found. The 2024 program gives no interval.
- **Object checks:** without the checks for shrubs, walls and posts, this program would list 331 false trunks instead of 8, and find 16 more real ones.
- **Still weak:** 18 of the 20 missed trunks are in the forest.

These are simulated scans, not field measurements. None of the nine was used to develop the program, but they come from the simulator it was developed on. Real trunks will have larger errors.

Method and details: [paper (PDF)](paper/2026/paper.pdf). To repeat the test: [experiments.py](paper/2026/experiments.py). Results from a real drive: [real-data findings](docs/real_data/README.md).

## Tune the settings in a simulation

<img src="simulation/preview.jpg" width="800" alt="The simulation: a drone scans a forest canopy; settings on the left, the trunks found on the right"/>

[`simulation/index.html`](simulation/index.html) is a 3D scene in one file: download it and double-click it, no installation or internet needed. A rover and a drone scan a forest, a park and a city street by themselves, and a JavaScript version of this program's trunk detection runs on their points. Because the true trunks are known, you see at once what a setting does: trees found, false trunks and the DBH error.

1. Choose an area close to yours, and adjust the trees, the rover, the drone and the scanner.
2. Move the **Detection** sliders until the result is good. They are the settings of this program.
3. Give the profile a name and press **Export profile**.
4. In the web app, open **Import a profile** in the sidebar and choose the file. It is applied at once and stays in the *Site profile* list. On the command line, use the file directly:

```bash
fip inventory /data/plot.laz -o results --profile old-park-oaks.json
```

A profile tuned in the simulation is a starting point: check it on a real scan of the site. Details: [Rover simulation](simulation/README.md).

## Telling trees from other things

Street scenes and farmyards are full of things that look like trunks. The program rejects them with a reason, and every check can be switched off:

| Object | How it is recognised | Setting |
|---|---|---|
| Lamp, sign and signal posts | A bare shaft under 20 cm that ends abruptly although the scanner saw higher around it; a trunk fades out in its crown | `fit.reject_posts` |
| Pieces of house walls | Seen from one side, on a flat vertical plane at least 1.1 m long | `fit.reject_walls` |
| Posts of sheds and carports | The material above lies on one smooth roof plane | `fit.reject_roof_posts` |
| Shrubs, scatter, foliage | Too few points on a hollow, continuous trunk surface | `fit.reject_non_stems` |

Thicker bare columns are flagged for review instead, because a palm or a tall pine can look the same. Breast height is measured from the ground 0.3 to 1 m around the trunk (`fit.trunk_ground_ring`), because points on the root flare lift the ground directly under it.

## Documentation

| Page | Contents |
|---|---|
| [Install](docs/install.md) | Windows, Linux, source, Docker, self-test |
| [Quick start](docs/quick-start.md) | Demo plot, preferred input file, recommended workflow |
| [Using the web app](docs/web-app.md) | Sidebar steps, site and scanner profiles, airborne screening, results |
| [Using the command line](docs/command-line.md) | `fip` commands and options, tiling large clouds, georeferencing, drives |
| [Input data](docs/input-data.md) | Point cloud formats, units, ROS bags, KISS-ICP walkthrough |
| [Outputs](docs/outputs.md) | `trees.csv`, DXF, GeoJSON, segmented points, `run.json` |
| [Configuration](docs/configuration.md) | Settings file and main keys |
| [How the measurement works](docs/how-it-works.md) | Ground, segmentation, stem fit, intervals, trunk checks, real-data tests |
| [Finding the trunk, in sketches](docs/finding-the-trunk.md) | Each method as a picture: isolating, measuring, rejecting, limb removal |
| [Calibrating the confidence interval](docs/calibration.md) | Field measurements, `model_sd`, DBH offset |
| [Plugins](docs/plugins.md) | Readers, exporters, per-tree metrics |
| [Troubleshooting](docs/troubleshooting.md) | Symptoms and fixes |
| [Development and roadmap](docs/development.md) | Tests, CI, releases, project layout, roadmap |
| [Real-data findings](docs/real_data/README.md) | Results, images, to-do list from a real 11-minute drive |
| [Partly visible stems](docs/partly_visible_stems.md) | One-sided stem simulations, settings, limits |
| [Rover simulation](simulation/README.md) | Controls, settings profile export, relation to main program |
| [Roadmap](TODO.md) | Completed and open work |


---

## Citation

This software extends the code of the following paper. If you use it in academic work, please cite:

```bibtex
@inproceedings{malladi2024icra,
  author = {M.V.R. Malladi and T. Guadagnino and L. Lobefaro and M. Mattamala and H. Griess and J. Schweier and N. Chebrolu and M. Fallon and J. Behley and C. Stachniss},
  title = {{Tree Instance Segmentation and Traits Estimation for Forestry Environments Exploiting LiDAR Data Collected by Mobile Robots}},
  booktitle = icra,
  year = 2024,
  codeurl = {https://github.com/PRBonn/forest_inventory_pipeline}
}
```

Original research code: [PRBonn/forest_inventory_pipeline](https://github.com/PRBonn/forest_inventory_pipeline) · paper: [PDF](https://www.ipb.uni-bonn.de/pdfs/malladi2024icra.pdf) · test data: [DigiForests dataset](https://github.com/PRBonn/digiforests).

## License

MIT. See [LICENSE](LICENSE).
