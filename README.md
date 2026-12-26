<div align="center">
  <h1>LiDAR Tree Inventory</h1>
  <p><b>Find trees in LiDAR point clouds, fit each stem, and measure DBH with a confidence interval.</b></p>
  <p>
    <a href="docs/install.md"><img src="https://img.shields.io/badge/Windows-0078D6?logo=windows&logoColor=white" /></a>
    <a href="docs/install.md"><img src="https://img.shields.io/badge/Linux-FCC624?logo=linux&logoColor=black" /></a>
    <a href="https://github.com/band72/lidar-historic-trees/actions/workflows/ci.yml"><img src="https://github.com/band72/lidar-historic-trees/actions/workflows/ci.yml/badge.svg" /></a>
    <a href="LICENSE"><img src="https://img.shields.io/badge/License-MIT-blue.svg?style=flat-square" /></a>
  </p>
  <img src="doc/motivation.png" width="600"/>
  <br/>
  <img src="docs/lidar_historic_trees_sim_v5.gif" width="600" alt="LiDAR Historic Trees 3D Simulation"/>
  <p><a href="docs/lidar_historic_trees_sim_v5.html">Open interactive 3D LiDAR &amp; Historic Trees HTML simulation</a></p>
</div>

LiDAR Tree Inventory turns a point cloud of a forest plot into a tree list. For every tree it reports:

- position (x, y) and the **real-world elevation** of the ground and of the breast-height plane
- **DBH** (diameter at breast height) with a **confidence interval** (95 % by default) and a standard error
- quality flags that say when to distrust a measurement: one-sided scans, clutter, wide intervals
- basal area, plus any extra measurements added through plugins

Results can be explored in an interactive web app and exported as **CSV** (spreadsheets), **DXF** (CAD: DBH circles at true elevation), **GeoJSON** (GIS points or DBH circles) and a **segmented LAS/LAZ** point cloud. It reads PLY, PCD, LAS/LAZ (with units, CRS and ground classes from the header), text, NumPy and ROS bags.

It builds on the ICRA 2024 research code [PRBonn/forest_inventory_pipeline](https://github.com/PRBonn/forest_inventory_pipeline) (see [Citation](#citation)).

---

## Quick start

Install from the [latest release](https://github.com/band72/lidar-historic-trees/releases/latest) (Windows installer, Linux archive) or from source: see [Install](docs/install.md). No data yet? The demo plot is a synthetic forest with known DBH, so you can see how accurate the results and intervals are:

```bash
fip                                        # the web app: keep "Demo plot", press "Run tree extraction"
fip demo-data demo/plot.ply                # or from the command line
fip inventory demo/plot.ply -o results     # writes results/trees.csv, trees.dxf and fip.log
fip inventory /data/plot.laz -o results    # your own data: a LAS/LAZ file in a projected CRS is preferred
```

Open `results/trees.csv` in a spreadsheet, or `results/trees.dxf` in a CAD program. For real plots, follow the [recommended workflow](docs/quick-start.md#recommended-workflow).

## Documentation

| Page | What is in it |
|---|---|
| [Install](docs/install.md) | Windows, Linux, from source, Docker, and the self-test |
| [Quick start](docs/quick-start.md) | The demo plot, the preferred input file and the recommended workflow |
| [Using the web app](docs/web-app.md) | Sidebar steps, site and scanner profiles, airborne screening, results |
| [Using the command line](docs/command-line.md) | Every `fip` command and option, tiles for large clouds, georeferencing, drives |
| [Input data](docs/input-data.md) | Point cloud formats, units, ROS bags and the KISS-ICP walkthrough |
| [Outputs](docs/outputs.md) | `trees.csv`, DXF, GeoJSON, segmented points, `run.json` |
| [Configuration](docs/configuration.md) | The settings file and its main keys |
| [How the measurement works](docs/how-it-works.md) | Ground, segmentation, stem fit, intervals, trunk checks, real-data tests |
| [Calibrating the confidence interval](docs/calibration.md) | Field measurements, `model_sd` and the DBH offset |
| [Plugins](docs/plugins.md) | Readers, exporters and per-tree metrics |
| [Troubleshooting](docs/troubleshooting.md) | Symptoms and fixes |
| [Development and roadmap](docs/development.md) | Tests, CI, releases, project layout, roadmap |
| [Real-data findings](docs/real_data/README.md) | Results, images and the to-do list from a real 11-minute drive |
| [Partly visible stems](docs/partly_visible_stems.md) | Simulations behind the one-sided-stem handling, with settings and limits |
| [Rover simulation](simulation/README.md) | A rover and a drone scan a 3D forest, park and city in the browser; tune the detection settings with sliders |
| [Roadmap](TODO.md) | What is done and what is open |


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
