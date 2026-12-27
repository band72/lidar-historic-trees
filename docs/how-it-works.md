[← README](../README.md) · [Install](install.md) · [Quick start](quick-start.md) · [Web app](web-app.md) · [Command line](command-line.md) · [Input data](input-data.md) · [Outputs](outputs.md) · [Configuration](configuration.md) · **How it works** · [Calibration](calibration.md) · [Plugins](plugins.md) · [Troubleshooting](troubleshooting.md) · [Development](development.md)

# How the measurement works

New here? See the same steps [in sketches](finding-the-trunk.md) first.

1. **Ground.** The Cloth Simulation Filter separates ground points. A refinement step then removes stem bases that CSF labelled as ground. Without it, the terrain under each tree is lifted (about 0.4 m in tests), which moves the "1.3 m" band up the stem and biases DBH low on tapered stems.
2. **Height normalization.** Each point's height above the interpolated terrain is computed (inverse-distance weighting). The x and y coordinates are not changed.
3. **Tree segmentation.** Quickshift++ clusters a height slice into tree instances, as in the original paper. The setting `segment.lower_trunk_cores: true` finds the cluster cores on the lower trunk only (1.0-2.2 m), where crowns are less dense. It is off by default because on two real mobile-lidar segments it lost 12 real trunks and gained 6. If a cluster contains several stems at breast height (merged trees), they are split apart, and duplicate estimates of one stem are removed.
4. **Stem fit at breast height.** Only points in the band (breast height ± half-width) are used. A 3-point circle RANSAC gives a robust first guess. A robust Levenberg–Marquardt fit (Geman–McClure kernel, so branches and clutter are down-weighted) then refines a slightly tilted cylinder: centre, lean in two directions, and radius. DBH = 2 × radius.
5. **Confidence interval.**
   - **analytic**: a *cluster-robust* covariance of the fit, using angular sectors of the stem as clusters, with a Student-t interval. Neighbouring LiDAR points aren't independent (bark texture, non-round stems, scan lines). Treating them as independent would make the interval far too narrow, and sector clustering accounts for that. It's instant.
   - **bootstrap**: refits the stem many times on resampled angular sectors and takes the percentile interval. Slower, with fewer assumptions.
   - Both methods add the **systematic uncertainty** `model_sd` in quadrature. This covers error the scan can't reveal: non-circular stems, taper, segmentation mistakes.
   - Stems seen from one side also get the **unseen-part allowance** `view_sd` ([details](#stems-that-are-only-partly-visible)).
6. **Trunk check.** On real mobile-lidar data most raw clusters are not trunks: shrubs, fence posts, walls, foliage and sparse scatter. Fitting a circle to them gives confident-looking nonsense (DBH up to the 150 cm limit). A cluster is accepted as a tree only if, between 1.0 m and where its crown begins (at most 2.5 m):
   - most of its points (≥ 50 %, `min_stem_dominance`) lie on the fitted trunk surface;
   - that surface continues through ≥ 80 % of that height and reaches at least breast height + 0.3 m (`min_stem_continuity`), which short posts, stumps and shrubs fail (a 10 cm slice counts as occupied with 5 surface points, or 30 % of the trunk's typical slice when it is sparse, never under 3);
   - the inside is empty at breast height (≤ 20 % of points inside 60 % of the radius, `max_interior_fraction`), which foliage fails;
   - the seen surface carries ≥ 600 points per m² (`min_surface_density`) with ≥ 20 % of band points on it, which sparse scatter fails. A trunk of 30 cm or more (`sparse_trunk_min_dbh`, 0 = off) that nothing else can measure may have fewer, down to 80, when it is plainly a trunk: hollow, with little just outside its surface, unbroken from 1 to 2.5 m and seen over 45 % or more. It is always a *warning*;
   - the object reaches at least 1 m above breast height (`min_top_above_breast_height`), which low shrubs and stumps fail. Total tree height is deliberately *not* used: a vehicle lidar often cannot see crown tops above about 3 m near the sensor, so real trees can look only 3 m tall;
   - it is not a post (`reject_posts`): a shaft under 20 cm (`post_max_dbh`) without a crown around it that ends abruptly, although the scanner saw points higher up around it. A trunk fades out in its crown. In six simulated scans (forest, park, city; 360 trees) this and the wall check cut false trunks from 51 to 2 without losing a tree. Thicker shafts are left to `pole_action`, because palms look the same;
   - it is not a piece of a wall (`reject_walls`): seen over less than half of its circumference, with a vertical plane at least 1.1 m long through its surface;
   - it is not under a roof (`reject_roof_posts`): posts of sheds, carports and pole barns pass every check above. Above a post, the material lies on one smooth plane: at 3 cm tolerance, ≥ 20 % of the points within 0.5 m of the best plane over the post lie on it (`roof_layer_fraction`), spanning ≥ 30 % of the area within 1.5 m (`roof_min_span`). Real trees scored 8-12 % on the test drive, roofs 28-60 %, also with a tree crown hanging over the roof. The plane is fitted to the raw elevations: the terrain model's few-cm bumps, subtracted point by point, roughened roofs enough to hide them;
   - a stem seen over less than 45 % of its circumference (`one_sided_arc`) has ≥ 35 % of its breast-height points on the circle (`min_one_sided_inlier_ratio`): its diameter rests on the curvature of one side, which foliage, structures or two neighbouring stems cannot provide. On real data such clusters had given 100-130 cm "trees".

   **Stems seen through a gap.** A vehicle lidar often sees only a narrow strip of a trunk (60-90°) between a fence, a wall or other stems. With a few cm of registration blur, that strip fits a 1 m circle as well as the real 20 cm one, so the circle's diameter and centre are meaningless (on real data: 80-90 cm "DBH" for 20-35 cm stems, centres 30-40 cm off). When less than 25 % of the circumference is seen (`min_fit_arc_coverage`), the tree is therefore kept but measured differently (a strip also fixes no lean: if the free fit fails on tilt or radius, a vertical axis is assumed when a vertical circle also sees under 25 % and holds most of the band): `dbh_method` is *visible width (lower bound)*, the DBH is the strip's width (a chord is never wider than the diameter), `ci_low`/`ci_high` give the honest range (from the width, less 10 % for blur, up to the larger of the flattest circle that fits the strip and twice the width), the stem is placed half the width behind the strip, and the tree is a `warning`. A strip too flat for any stem showing 60° or more (a wall, fence or bench) is rejected. The position of these trees is reliable; their DBH is not a measurement, so filter on `dbh_method` before using DBH or basal area.

   Optionally, `min_dbh` (off by default; app: *Minimum DBH*) drops stems thinner than your inventory's threshold, often 7.5-12.7 cm (3-5 in). Shrub stems are usually thinner, but so are young trees.

   The crown base is the first 10 cm slice above breast height + 0.3 m where less than 35 % of the points are on the trunk (`crown_slice_dominance`). A lidar on a vehicle or backpack sees the underside of a low crown as a dense layer, which would otherwise count against the trunk of a tree whose crown starts at about 2 m.

   Rejected clusters are listed as `failed` with the reason (*"not trunk-like: ..."*). **Lower `min_surface_density` for sparse scans** (about 150 for UAV or distant terrestrial scans), or switch the check off with `reject_non_stems: false`. Free-standing poles (signposts, utility poles, a dead snag) are hollow vertical cylinders and pass; posts under a roof are rejected (above). Two cases are **flagged for the reviewer, not rejected** (a `warning`, and *◇ check: pole or shrub?* on the app's map), because a vehicle lidar cannot decide them: a **bare column** seen to 4 m or more with under 20 % of the material around it (`crown_share`) is a pole or a snag, but also a tall trunk whose crown is above the scanner's view (an old pine near the road); an object **under 3.6 m tall with a DBH of 30 cm or more** and almost nothing around it is a shrub, or a small tree whose crown starts below breast height (then the "DBH" is the crown's). On the test drive these flags picked out one pole, two dense shrubs and two small ornamental trees, and no tree with a crown. Exclude or keep them in the app; the review is saved and reapplied.
7. **Quality flags.** A tree becomes a *warning* when its arc coverage is below 40 % (`min_arc_coverage`; below 60 % it passes with a note and a wider interval), its CI is wide, or its inlier ratio is low (clutter). It becomes *failed* when it can't be measured (too few band points, no valid circle, implausible lean or size), or *canopy* when it can't be measured but [rises into a tree crown](#no-trunk-found-use-the-canopy). One tree failing never stops the run.

On synthetic plots with known truth (5 plots × 30 trees): all 150 trees found, no false detections, DBH RMSE about 0.25 cm, and the 95 % interval contained the true DBH for every tree. **Real scans have larger errors, so calibrate before relying on the intervals.**

## No trunk found: use the canopy

A crown often hides its own trunk. When an object is rejected but rises without a gap into a tree crown, it is kept with status `canopy` (`fit.canopy_fallback`, on by default): a **low-probability tree**, with a position and no measured DBH. It is on the maps and in the exports, and left out of DBH and basal-area totals.

- **DBH estimated from the crown:** the crown's height and width give a rough DBH with the global equation of [Jucker et al. 2017](https://doi.org/10.1111/gcb.13388): `DBH (cm) = 0.557 × (height × crown diameter)^0.809`, in metres. `dbh_method` then says `canopy allometry (estimate)`, and `ci_low` and `ci_high` hold the equation's 95 % spread for single trees: **0.4 to 2.4 times the estimate**. A 20 m tree with an 8 m crown gives 34 cm, with a range of 14-82 cm. It is **not a measurement**: it stays out of DBH and basal-area totals, calibration and the matching of segments. A scanner on the ground often misses the top of the tree, so the estimate tends to be low.
- **What counts as a crown:** within 2.5 m, at least 4 m² of material at least 1.5 m deep, reaching 4 m or more above ground (`canopy_min_height`), and scattered in all directions as foliage is. Roofs, walls and wires are smooth, so they do not count.
- **What stays rejected:** objects recognised as something else (roof posts, lamp posts, walls, low shrubs), and anything within 3 m of a measured tree or of another tree of this kind.
- **The position** is that of the object under the crown, not the middle of the crown.
- **Check them.** On three clips of real scans it kept 90 of 274 rejected objects. Many stand at the foot of large oaks, but in a dense hedge or tree line the count is only a rough guide. None has been checked in the field.

## Second look at rejected trunks

The trunk checks judge everything the clustering put in one object. A real trunk can fail them because it stands in a shrub, has few points, was cut off low by the clustering, or has flat branches above it that look like a roof. With `fit.follow_shaft` (on by default; app: *Second look at rejected trunks*), a rejected object is measured once more without those checks. **Trees that already fit are not touched.** It is kept, always as a `warning` with `shaft_followed` = `yes` and the original reason in its message, when all of this holds:

- **A clear circle at breast height:** seen over at least 45 % of the circumference, with half of the points on it, or over 70 % with a tenth of the points on it.
- **A shaft above it:** in the whole scan, the same circle goes on from 0.3 to 1.7 m above breast height, without gaps, hollow, and with little beside it. Bins, stumps and shrubs end before that.
- **A crown:** at least half of the material above 2.5 m lies away from the shaft.
- **Not a post or a wall:** the roof, post and wall checks still apply. A stem under 20 cm also needs branches along 64 % of its shaft, and one under 12 cm gets no second look, because a lamp deep in a crown looks like a sapling.

An object rejected as a roof post is kept in the same way when its trunk goes on 0.3 to 1.3 m above the "roof": a post ends there.

**Tested on simulated scans with known trunks.** The limits were set on 27 scans. On nine new ones it found 535 of 540 trunks instead of 521, with 11 false trunks both times. On a real backpack map it added 3 trees to 35, and on six clips of a vehicle drive none. **None of the real ones has been checked in the field.**

## Limb removal for rejected clusters

Limbs can hide a trunk from the stem fit. With `fit.rain_retry: true` (off by default; app: *Limb removal (rain)*), a cluster the stem fit rejected gets a second try without its limb points. **Trees that fit anyway are never filtered, so their DBH does not change.**

The program simulates rain: a drop on each point runs downhill from point to point. On a trunk it runs almost straight down to the base; on a limb it runs sideways, or drips off. Only points whose drop reaches the base along a path steeper than `fit.rain_cutoff_deg` (default 65° above horizontal, 45-80) are kept. Drops cross scan gaps of up to 50 cm.

- **Cutoff angle.** Higher removes steeper limbs, but above 90° minus `max_tilt_deg` (67.5° by default) it also starts to remove leaning trunks that are otherwise allowed. The app and the log warn about this.
- **Checks.** The remaining points go through the same fit and the same trunk, roof, post and wall checks. At least 45 % of the circumference must be visible (`one_sided_arc`).
- **Result.** A recovered tree is always a `warning`, has `rain_filtered` = `yes`, and keeps the original rejection reason in its message. Look at each one before counting it.

**Expect few.** On the scans tested, most rejected clusters are not trees, and the filter recovered only a handful out of hundreds. Clusters with too few points at breast height get no second try, because removing points cannot help them.

## Tested on real data

The pipeline has been run on a real 11-minute drive at a rural site in north Florida (vehicle-mounted Ouster 64-beam lidar, standalone GNSS), stitched in six segments and merged into one map of **260 trees**. No field DBH exists yet, so these are plausibility checks, not accuracy figures. Image review of the results is what shaped the trunk check, the roof check, the lower-bound DBH for narrow strips, and the merging of segments.

**[Findings, images and the to-do list →](real_data/README.md)**

<img src="real_data/2022-03-08_drive/drive_map.png" width="360" alt="Merged map of the whole drive: 260 trees along the routes of six segments"/>

## Stems that are only partly visible

When the scan sees only one side of a trunk, the program still measures it, says how much of the circumference it saw (`arc_coverage`), **flags it as a `warning`** below 40 %, and **widens its interval** for the part it could not see. A round stem is measured well even from half its circumference (0.1-0.2 cm error in simulation); a stem that is not round cannot be recognised from one side and can be off by more than 10 %. With `--complete-partial` (app: *Complete partly seen stems*), a stem seen over less than 60 % is also measured over a taller window, where a moving scanner may have seen other sides.

What to do: scan from at least two sides where you can; review the flagged trees (filter by `warning`, or sort by `arc_coverage`); and tape-measure some of them for [calibration](calibration.md).

**[The simulations behind this, the settings and the limits →](partly_visible_stems.md)**
