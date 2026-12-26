# Rain filter for rejected clusters: design

Status: approved and built (2026-12-26), in `python/forest_inventory_pipeline/rain.py`.

## Intent

Limb points can hide a trunk from the stem fit. Simulated rain separates them: a drop placed on
a trunk point runs almost straight down to the base, and a drop on a limb runs sideways or
drips off. Clusters the stem fit rejects get a second try with their limb points removed.

**Goals**
- Recover real trees that limbs made the stem fit reject.
- Let the user set how steep a limb may be before it counts as trunk (slider).
- Make every recovered tree easy to find and review.

**Non-goals**
- Changing any tree that already fits. Accepted trees never pass through the filter.
- Loosening the trunk, roof, post or wall checks.
- Porting the filter to the browser simulation.

**Failure would be:** recovered posts, walls or shrubs counted as good trees.

## Approaches

1. **Second try on rejected clusters (chosen by the user).** Existing measurements cannot change.
2. Filter every cluster before fitting. Simpler, but moves existing DBH values.
3. Horizontal-direction test only. Misses steep limbs (1 % of 60 degree limb points removed).

## Behaviour

1. A cluster fails the stem fit. If the filter is on, and the failure was not "too few points in
   the breast-height band" (removing points cannot help), it gets one retry.
2. The points are thinned to 2 cm for the flow calculation; the result is mapped back to all points.
3. Each point's drop moves to the steepest lower neighbour within 7 cm. With none, it falls up to
   50 cm, landing within 6 cm plus the sideways drift the cutoff angle allows. This crosses scan gaps.
4. A point is kept when its drop reaches the base of the cluster and its path over the first
   30 cm of descent is at least as steep as the cutoff angle.
5. The kept points go through the normal fit, with every existing check unchanged, including the
   roof, post, wall and bare-column checks afterwards.
6. A retry is accepted only with at least 45 % of the circumference seen (`one_sided_arc`) and a
   real diameter, not a "visible width" lower bound.
7. A recovered tree always has status `warning`, with a message giving the original rejection
   reason, the cutoff and the share of points removed. A new CSV column `rain_filtered` says `yes`.
8. If a recovered tree overlaps a tree that fitted normally, the normal one is kept.
9. If the retry fails, the cluster keeps its original rejection message.

## Settings

| Setting | Default | Range | In the app (new "Limb removal (rain)" section) |
|---|---|---|---|
| `fit.rain_retry` | `false` | on/off | Toggle: "Retry rejected clusters without their limbs" |
| `fit.rain_cutoff_deg` | `65` | 45-80 | Slider: "Limb cutoff angle (degrees above horizontal)", greyed out when the toggle is off |

Slider help: "Limbs flatter than this are removed. Higher removes steeper limbs, but also starts to
remove leaning trunks."

A trunk leaning L degrees has a path at 90 - L degrees. When the cutoff is above
90 - `max_tilt_deg` (67.5 at the default lean limit, 60 with the 30 degree profiles), the app and
the log warn that allowed leaning trunks may be cut. The value is never changed silently.

Both settings go in `config/inventory.yaml`, the profiles and the settings export. The step
(7 cm), gap (50 cm) and path length (30 cm) are named constants, not settings.

## Evidence (throwaway test, 2026-12-26)

Simulated 30 cm trunk scanned from one side, 1-4 m high, limbs 6 cm thick, 2 plots per cell:

| Cutoff | 60 | 65 | 70 | 75 | 80 |
|---|---|---|---|---|---|
| 30 degree limb points removed | 73 % | 80 % | 85 % | 91 % | 95 % |
| 45 degree limb points removed | 65 % | 72 % | 79 % | 87 % | 95 % |
| 60 degree limb points removed | 3 % | 41 % | 66 % | 80 % | 91 % |
| Upright trunk kept, 25 cm scan gap | 100 % | 100 % | 99 % | 99 % | 95 % |
| Trunk leaning 20 degrees kept | 99 % | 98 % | 87 % | 50 % | 30 % |

Level limbs lose only 47 % at 65 degrees with gap crossing (69 % without the sideways drift), the
price of keeping leaning trunks with gaps.

Real rejected clusters at 65 degrees, without rule 6:

| Data | Retried | Recovered | Random removal of as many points |
|---|---|---|---|
| Backpack map, whole | 724 | 4 | 1 |
| 2022-03-08 drive map, three 60 m blocks | 292 | 0 | 0 |
| Tree rows (test data) | 4 | 0 | not run |
| Shed posts (test data; must stay rejected) | 13 | 0 | not run |

In side and top view, 2 of the 4 look like real trees (21 cm; 7 cm under a low crown), one is a
false fit and one is doubtful. Rule 6 keeps the first two and drops the others, but it was chosen
after seeing these four, so it needs checking on other scans.

**Conclusion:** the gain is small on this data, so the filter ships off by default. Time was
2-18 s per block, about as long as the rest of the run on the slowest.

## Tests

- Limb removal and trunk retention at several angles, with gaps and lean, against the table above.
- Off by default; switching it on changes no tree that already fits (`tree_rows`, synthetic plots).
- `shed_row` posts all stay rejected with it on.
- A limb-covered synthetic trunk that is rejected today is recovered as `warning`.
- Same result on every run and for any number of threads.
- The slider, the lean warning, and the settings in the YAML file and profiles.

## Left to the builder

Module layout (suggested: a new `rain.py`, called where `fit_trees` handles a `FitError`), and
speeding up the per-point loops.

## Follow-up, not part of this design: trunk centre from crossing limbs

User's idea: seen from above, ignoring height, limbs point at the trunk axis, so the lines of two
limbs cross at its centre. It needs no view of the trunk's far side, which is what one-sided stems
lack. The limb points this filter removes are its input.

Throwaway test: on simulated trees seen from one side, two alternating limbs gave the centre to
2.5-3.5 cm (median), but limbs were usable in only 26 of 48 trees. On real scans a usable pair was
found on 1 of 18 fitted trees, 22 cm from the fitted centre (15 cm DBH). Limbs that are directly opposite
each other lie on one line and do not fix a crossing point.

Second test, using all points 2-12 m high within 3 m of each trunk (2026-12-26). Simulated crowns:
centre within 1 cm on 10 of 10. Real scans (tree rows, half of the backpack map, two 40 m blocks of
the 2 cm drive map), 33 fitted trees:

- Strict limb detector: no crossing found on any of the 30 trees it was run on.
- Loosened detector: a crossing on 10 of 33, median 30 cm from the fitted centre, 2 within 15 cm.
  Randomised limb directions gave 55-73 cm, so the signal is real but far too coarse for DBH.
- With three or more limbs meeting (5 trees) the median was 16 cm.

Why: the tree-row scan stops near 5 m, and the crowns in the backpack map are scattered points, not
clean limbs. The crossing is also the centre at limb height, not breast height: a 5 degree lean moves
it about 40 cm over 4.5 m, so it would have to be corrected for lean.

Decision proposed: do not build it for these scans. Try again on a dense tripod or drone scan in
which limbs are visible.
