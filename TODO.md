# Tree Detection Robustness — Recommendations & TODO

## Implemented in v0.1.14
- [x] **Package Versioning (`v0.1.14`)**: Bumped `pyproject.toml`, exported `__version__` in `forest_inventory_pipeline/__init__.py`, and updated `software_version()` fallback.
- [x] **Vertical Continuity Check in `split_multi_stem()`**: Require stem components in the breast-height band to have supporting points outside the band within `max(0.35, 2 * stem_gap)` XY radius so isolated branch blobs are not split as extra stems.
- [x] **Wider Deduplication for `visible width (lower bound)` Fits**: Expanded `dedupe_stems()` merge distance to `1.5 * max(radius_i, radius_j)` when either fit is a partial-arc visible-width estimate.
- [x] **Ground-Offset Auto-Correction (`correct_ground_offset`)**: Added `FitParams.correct_ground_offset` to optionally re-fit stems whose `ground_offset` exceeds `ground_check_tolerance` using the local 3 m $L_1$ terrain plane.

## Remaining Recommendations (Future Work)
- [x] **Restrict 2D Quickshift++ Core Finding to a Lower Trunk Sub-Slice (`proj_and_cluster.py`)**: Find cores on the `1.0–2.2 m` sub-slice and map labels to the full cloud before assignment; fall back to the full slice when the lower slice is too sparse.
- [x] **PCA-Weighted 2D RANSAC Seeds (`robust_fit.py`)**: Added an opt-in voxel-neighborhood PCA weight for seed sampling; vertical, linear neighborhoods receive more weight. Enable with `fit.pca_seed_filter: true`.
- [x] **Distance-Adaptive `min_surface_density` (`robust_fit.py`)**: Added an opt-in local nearest-neighbor spacing adjustment with a 25% floor. Enable with `fit.adaptive_surface_density: true`.

## Codebase Review Recommendations (2026-12-08)
- [x] **Preflight LAS/LAZ Memory Before Full Reads (`guards.py`, `fip.py`)**: Full, uncropped LAS/LAZ inputs are estimated from their headers before point loading. Cropped, tiled, and non-LAS inputs still rely on later checks; preflight sizing for those paths remains future work.
- [ ] **Validate DBH Confidence Interval Coverage on Field Data (`robust_fit.py`, `calibration.py`)**: `fip calibrate` now reports error and coverage by arc-coverage and DBH strata. Validate on held-out field measurements spanning scanners and species; suitable reference data is required for this step.
- [x] **Split Oversized Application and CLI Modules (`app/streamlit_app.py`, `fip.py`, `inventory.py`)**: Extracted result tables/charts (`app/results_view.py`), 3D Gaussian splats (`app/splats.py`), and calibration/log panels (`app/panels.py`).
- [x] **Offer WGS84 GeoJSON for Interoperability (`plugins/builtin/geojson_export.py`)**: Added `-E geojson.to_wgs84=true` (requires the `gis` extra and a projected CRS) for RFC 7946 CRS84 longitude/latitude output; projected export remains available.
- [x] **Verify the Eigen Source Archive (`cpp/3rdparty/eigen/eigen.cmake`)**: Pinned the archive SHA-256 in CMake FetchContent.
- [x] **Include Python 3.11 in CI (`.github/workflows/ci.yml`)**: Added Python 3.11 to the Linux test matrix.

## New Recommendations (2026-12-20)
- [ ] **Fix Synthetic Self-Test Recall (`fip.py:pipeline_ok`, `robust_fit.py`)**: `fip self-test` currently finds 6/10 synthetic trees (4 rejected at `min_stem_continuity = 0.8` / `only reaches 2.2 m`). Adjust synthetic tree heights or `min_stem_continuity` tolerance so `fip self-test` passes reliably.
- [ ] **Filter All Explicit `FitParams` Keys from `profile_extra` (`app/streamlit_app.py`)**: Generalize the `max_band_half_width` filter in `sidebar_fit()` to exclude all explicitly passed `FitParams` keyword arguments so future profile additions cannot trigger `TypeError`.
- [ ] **Default `--clean` in Local PyInstaller Builds (`packaging/README.md`)**: Document `--clean` for `pyinstaller packaging/fip.spec --noconfirm --clean` to prevent stale `PYZ-00.pyz` `zlib.error` archive corruption when upgrading local builds.
- [ ] **Airborne LiDAR Crown-Fit Guard (`inventory.py`, `streamlit_app.py`)**: On sparse airborne USGS/FDEM LAZ scans (e.g. `USGS_LPC_FL_Peninsular_FDEM_2018...`, 72M pts), stem-band fitting produced `Mean DBH 90.7 in` with 100% warnings (0 ok). Auto-suggest **Airborne canopy screening** mode when >90% of fitted trees have warnings and median DBH > 1.0 m.
- [ ] **Single-Pass Tile Partitioning for Large LAZ Files (`tiling.py`)**: `run_tiled()` currently re-reads and crops the 72M-point `.laz` file once per tile (~5.5 s/tile). Streaming points into tile buckets in one pass would cut multi-tile I/O time by 5–10x.
