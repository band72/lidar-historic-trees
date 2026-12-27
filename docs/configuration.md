[← README](../README.md) · [Install](install.md) · [Quick start](quick-start.md) · [Web app](web-app.md) · [Command line](command-line.md) · [Input data](input-data.md) · [Outputs](outputs.md) · **Configuration** · [How it works](how-it-works.md) · [Calibration](calibration.md) · [Plugins](plugins.md) · [Troubleshooting](troubleshooting.md) · [Development](development.md)

# Configuration

Every setting has a sensible default. To change them for the command line, copy [`config/inventory.yaml`](../config/inventory.yaml), edit it, and pass it with `-c`. That file documents every key. The main ones:

```yaml
ground:
  cloth_resolution: 0.5     # CSF grid (m)
  rigidness: 3              # 1 steep ... 3 flat
  refine_tolerance: 0.15    # remove "ground" points this far above the terrain (stem bases)
segment:
  k: 150                    # clustering neighbours
  beta: 0.5                 # cluster merging
  min_z: 1.0                # height slice used to find trees
  max_z: 4.0
fit:
  breast_height: 1.3
  band_half_width: 0.25
  confidence: 0.95
  ci_method: analytic       # or bootstrap
  model_sd: 0.005           # systematic uncertainty (m); calibrate it
  split_stems: true         # recover trees merged by segmentation (requires vertical continuity)
  trunk_ground_ring: true   # breast height above the ground 0.3-1 m around the trunk, not above the root flare
  reject_posts: true        # lamp, sign and signal posts thinner than post_max_dbh (0.20 m)
  canopy_fallback: true     # no trunk found under a tree crown: a low-probability tree, DBH only estimated
  reject_walls: true        # pieces of house walls seen from one side
  follow_shaft: true        # second look: keep a rejected object whose trunk goes on up to a crown, as a warning
  correct_ground_offset: false  # true: re-fit stems whose ground_offset exceeds ground_check_tolerance
  min_arc_coverage: 0.4     # stems scanned from fewer sides than this are flagged
  complete_partial_stems: false  # true: measure flagged stems over a taller window to see more of the circle
  full_height_taper: false  # experimental: fit all points in the segmented stem-height slice
  rain_retry: false         # true: clusters the stem fit rejected get a second try without their limb points
  rain_cutoff_deg: 65       # ... limbs flatter than this (degrees above horizontal, 45-80) are removed
  pca_seed_filter: false    # bias the RANSAC seeds toward vertical, linear neighbourhoods
  sparse_trunk_min_dbh: 0.30  # wide, hollow, unbroken trunks from this DBH (m) may be sparser than min_surface_density; 0 = off
  adaptive_surface_density: false  # scale min_surface_density with the local point spacing
  ovality_sd: 0.03          # assumed stem non-roundness; widens intervals of partly seen stems
```

Invalid values are rejected with a message naming the setting and its valid range.
