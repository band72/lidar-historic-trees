[← README](../README.md) · [Install](install.md) · [Quick start](quick-start.md) · [Web app](web-app.md) · [Command line](command-line.md) · [Input data](input-data.md) · [Outputs](outputs.md) · [Configuration](configuration.md) · [How it works](how-it-works.md) · [Calibration](calibration.md) · [Plugins](plugins.md) · [Troubleshooting](troubleshooting.md) · **Development**

# Development and roadmap

```bash
pip install -e ".[test,app,las]" rosbags ruff
make check        # lint, the test suite under CI's settings, and the accuracy benchmark
```

`make check` runs what CI and the release build run; do it before tagging a release. When building the installer locally, pass `--clean` to PyInstaller (see [packaging/README.md](../packaging/README.md)). Its parts: `make lint` (ruff on this project's modules), `LOG_LEVEL=warn pytest -q tests` (fitting, intervals, readers, exports, plugins, real-data fixtures, end-to-end, web app), and `python scripts/evaluation/benchmark_synthetic.py` (accuracy against known truth; exits 1 on a regression).

**Before releasing a segmentation or fitting change**, also compare a full real segment. The synthetic plots and small fixtures passed a change that lost 11 real trunks on one segment. Run `fip inventory segment.laz -o before -e csv` with the released version and `-o after` with the change, then `python scripts/evaluation/compare_inventories.py before/trees.csv after/trees.csv`. It lists the lost and gained trees and exits 1 when any were lost (`--max-lost N` allows some); look at both lists in the cloud. Set `OMP_NUM_THREADS=1` for both runs: with more threads the ground filter varies slightly from run to run, even at the same thread count. That alone moved 0 to 3 borderline trees between runs of the same code on a 44 M-point segment.

| Folder | Contents |
|---|---|
| `python/forest_inventory_pipeline/` | The package: `inventory.py` (pipeline stages), `stem_fitting.py` (fits every candidate), `results.py` (summaries, exclusions, additions), `params.py` (settings), `traits/dbh/` (stem fit, interval and trunk checks), `app/` (web app: `streamlit_app.py` is the page, `runs.py` the slow stages, `airborne_page.py` the airborne results), `plugins/` (plugin API and built-ins), `fip.py` (CLI) |
| `cpp/` | The quickshift++ C++ extension |
| `plugins/` | Example external plugins |
| `config/` | Settings files |
| `packaging/` | Installer build: PyInstaller spec, Inno Setup script, Linux installer. See [packaging/README.md](../packaging/README.md) |
| `tests/` | pytest suite |
| `.claude/agents/` | Claude Code subagents for testing, measurement review, plugin building and data inspection |

**CI**: every pull request and every push to `main` runs the tests on Linux (Python 3.10, 3.11 and 3.12) and Windows (Python 3.12). A **weekly health check** (Mondays) reruns the tests and the accuracy benchmark with the latest dependency versions and audits them for known vulnerabilities. **Releases**: pushing a `vX.Y.Z` tag builds both installers on GitHub Actions, tests them (test suite, frozen self-test, a silent install and uninstall), and publishes a GitHub Release with checksums.

## Roadmap

The full list, with the reasoning behind each item, is in [TODO.md](../TODO.md).

| Status | Item |
| :---: | :--- |
| open | **Validate the DBH confidence interval on held-out field data.** `fip calibrate` already reports error and coverage by arc-coverage and DBH strata; checking it across scanners and species needs tape-measured reference trees |
| done | Stem-fit robustness: vertical-continuity check when splitting stems, wider de-duplication of lower-bound fits, ground-offset auto-correction, PCA-weighted RANSAC seeds, distance-adaptive surface density |
| done | Segmentation: optional cluster cores on the lower trunk (`lower_trunk_cores`, off by default); reading a LAS/LAZ file once when tiling |
| done | Safety and interoperability: LAS/LAZ memory preflight, WGS84 GeoJSON, pinned Eigen checksum, Python 3.11 in CI, split application modules, airborne crown-fit hint |
