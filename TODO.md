# Tree Detection Robustness — Recommendations & TODO

## Implemented in v0.1.14
- [x] **Package Versioning (`v0.1.14`)**: Bumped `pyproject.toml`, exported `__version__` in `forest_inventory_pipeline/__init__.py`, and updated `software_version()` fallback.
- [x] **Vertical Continuity Check in `split_multi_stem()`**: Require stem components in the breast-height band to have supporting points outside the band within `max(0.35, 2 * stem_gap)` XY radius so isolated branch blobs are not split as extra stems.
- [x] **Wider Deduplication for `visible width (lower bound)` Fits**: Expanded `dedupe_stems()` merge distance to `1.5 * max(radius_i, radius_j)` when either fit is a partial-arc visible-width estimate.
- [x] **Ground-Offset Auto-Correction (`correct_ground_offset`)**: Added `FitParams.correct_ground_offset` to optionally re-fit stems whose `ground_offset` exceeds `ground_check_tolerance` using the local 3 m $L_1$ terrain plane.

## Remaining Recommendations (Future Work)
- [ ] **Restrict 2D Quickshift++ Core Finding to a Lower Trunk Sub-Slice (`proj_and_cluster.py`)**: Find `cores` on a cleaner lower trunk sub-slice (e.g., `1.0–2.2 m`) and map indices back before running `cluster_to_cores()` on the full `[1.0, 4.0 m]` cloud so low crowns do not merge neighboring stems.
- [ ] **PCA Linearity Pre-Filter Before 2D RANSAC (`robust_fit.py`)**: Down-weight non-vertical / isotropic foliage scatter using voxelized $3\times 3$ PCA covariance before running `ransac_circle()` in `_fit_once()`.
- [ ] **Distance-Adaptive `min_surface_density` (`robust_fit.py`)**: Scale `min_surface_density` dynamically against local non-ground point density (or range from sensor trajectory) so distant trees are not rejected as sparse scatter.
