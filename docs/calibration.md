[← README](../README.md) · [Install](install.md) · [Quick start](quick-start.md) · [Web app](web-app.md) · [Command line](command-line.md) · [Input data](input-data.md) · [Outputs](outputs.md) · [Configuration](configuration.md) · [How it works](how-it-works.md) · **Calibration** · [Plugins](plugins.md) · [Troubleshooting](troubleshooting.md) · [Development](development.md)

# Calibrating the confidence interval

The interval is only honest if the systematic uncertainty matches your data: your scanner, forest type and bark. Measure some trees in the field and let the software estimate it.

1. Measure DBH with a tape on 15–30 trees in the plot, and record their positions in **the same coordinate system as the point cloud**.
2. Save them as a CSV with columns `x`, `y` and `dbh` (in cm or m; the unit is detected automatically).
3. Run the inventory, then:
   ```bash
   fip calibrate out/trees.csv field.csv
   ```
   It reports the matched trees, bias, RMSE, the current CI coverage, and a **suggested `model_sd`**.
4. Re-run with `--model-sd <value>`, or set `fit.model_sd` in your config. In the web app, use the **Calibration** tab and press **Apply suggested value**.

## DBH offset: removing a bias measured in the field

If the scanned DBH is on average larger or smaller than the tape (registration blur, bark, how the tape is read), every tree is off by about the same amount. **`fit.dbh_offset`** adds a fixed correction to every DBH and to both ends of its interval, within **±2 cm**.

- **Set it from calibration, not by eye.** `fip calibrate` (and the app's **Calibration** tab) reports the bias with its uncertainty. When the bias is clearly more than noise (more than twice its standard error), it suggests the offset that removes it: *"suggested DBH offset −0.9 cm (re-run with --dbh-offset-cm -0.9)"*. In the app, **Apply suggested DBH offset** sets the slider (*3 · Fit stems*, under *Systematic uncertainty*); on the command line, `--dbh-offset-cm`. Calibrating again a run that already used an offset suggests the new total (the run's `dbh_offset_cm` column is read).
- **Only for a constant bias.** Calibration also checks whether the error grows with tree size. If scans read, say, 6 % large, a constant offset would over-correct small trees and under-correct big ones, so it warns instead of suggesting a number: check the breast height, the ground and the units.
- **±2 cm is a deliberate limit.** A bias larger than that is a sign of something else wrong (breast height, ground, units), not something to correct away; the suggestion is capped and says so.
- **Corrected results are marked.** Each tree gets `dbh_offset_cm` in the CSV, its message notes the correction, and `run.json` records it. The offset is not part of site profiles: like the systematic uncertainty, it belongs to your scanner and field conditions.
- **Recalibrate** after changing the scanner, its settings, or the kind of site.
