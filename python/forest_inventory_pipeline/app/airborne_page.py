"""The page of an airborne run: crown candidates, the stem pass and the package to download."""

from __future__ import annotations

import io
import json
import time
from dataclasses import asdict
from pathlib import Path

import numpy as np
import pandas as pd
import plotly.graph_objects as go
import streamlit as st

from forest_inventory_pipeline import inventory as inv
from forest_inventory_pipeline import profiles as site_profiles
from forest_inventory_pipeline.app.airborne import bundle_drawings, crown_csv, crown_table, measure
from forest_inventory_pipeline.app.common import app_version, fail
from forest_inventory_pipeline.app.file_browser import browse, save_pref
from forest_inventory_pipeline.app.geo_panels import symbol_scale
from forest_inventory_pipeline.app.styles import DisplayUnits
from forest_inventory_pipeline.traits.dbh.robust_fit import FitParams
from forest_inventory_pipeline.utils import logger


def measure_crowns(seg: dict) -> list:
    """The run's canopy candidates measured once per run, not on every rerun."""
    if "crowns" not in seg:
        seg["crowns"] = measure(seg.get("trees", {}), getattr(seg.get("sp"), "max_z", np.inf))
    return seg["crowns"]


@st.fragment
def _canopy_map(df: pd.DataFrame, units: DisplayUnits) -> None:
    """The crown candidates; a fragment, so that the size slider redraws only this map."""
    scale = symbol_scale("canopy_symbol_scale")
    fig = go.Figure(go.Scattergl(
        x=df.x_display,
        y=df.y_display,
        mode="markers",
        marker=dict(
            size=np.clip(np.sqrt(df.points) * 0.25, 5, 18) * scale,
            color=df.top_height_m,
            colorscale="Viridis",
            colorbar=dict(title="Top (m)"),
            showscale=True,
        ),
        customdata=np.c_[df.candidate, df.top_height_m, df.points],
        hovertemplate="Candidate %{customdata[0]}<br>95th percentile %{customdata[1]:.1f} m"
        "<br>%{customdata[2]} points<extra></extra>",
    ))
    fig.update_layout(
        height=560,
        xaxis_title=f"x ({units.ul})",
        yaxis_title=f"y ({units.ul})",
        yaxis_scaleanchor="x",
        yaxis_scaleratio=1,
        margin=dict(l=10, r=10, t=20, b=10),
    )
    st.plotly_chart(fig, width="stretch")


def canopy_screen_panel(seg: dict, units: DisplayUnits) -> None:
    """Show canopy segmentation candidates without presenting them as measured trees."""
    st.subheader("Airborne canopy screening")
    st.warning(
        "These are height-slice clusters for review, not validated individual crowns or stem "
        "locations. DBH is calculated in a separate stem pass when returns support it; see the "
        "stem results below."
    )
    df = crown_table(measure_crowns(seg), units)
    if df.empty:
        st.info("No canopy candidates were found in the selected height range.")
        return
    c1, c2, c3 = st.columns(3)
    c1.metric("Canopy candidates", f"{len(df):,}")
    c2.metric("Median 95th-percentile height", f"{df.top_height_m.median():.1f} m")
    c3.metric("Selected height range", f"{seg['sp'].min_z:.1f}–{seg['sp'].max_z:.1f} m")
    _canopy_map(df, units)
    st.caption(
        "`dbh_estimate` is worked out from height and crown width with a published equation "
        "(Jucker et al. 2017). It is not a measurement: the true DBH of a single tree can be "
        "0.4 to 2.4 times as large."
    )
    st.dataframe(crown_csv(df, units), hide_index=True, width="stretch")
    st.download_button(
        "Download canopy candidates CSV",
        crown_csv(df, units).to_csv(index=False),
        "canopy_candidates.csv",
        "text/csv",
    )


def _airborne_stem_warning(records) -> str | None:
    """Says so when the stem pass of an airborne run measured crowns instead of trunks."""
    check = inv.airborne_crown_fit_check(records)
    if not check:
        return None
    return (
        f"{check['warning_share']:.0%} of the {check['fitted']:,} measured stems have warnings and "
        f"their median DBH is {check['median_dbh_m'] * 100:.0f} cm. These are most likely crowns or "
        "clutter, not trunks: do not use these diameters."
    )


def stem_results_panel(seg: dict, units: DisplayUnits) -> None:
    """Show stem-fit results, including failed attempts, alongside airborne candidates."""
    st.subheader("Stem calculations (DBH)")
    records = seg.get("stem_records") or []
    if not records:
        if seg.get("stem_error"):
            st.error(f"Stem calculation pass could not complete: {seg['stem_error']}")
        else:
            st.info(
                "Stem calculation was not run. Enable **Also calculate stems and DBH where returns "
                "support it** and rerun extraction."
            )
        return
    fitted = [r for r in records if r.fitted]
    failed = len(records) - len(fitted)
    band_supported = sum(r.n_band_points >= (seg.get("stem_fit") or {}).get("min_band_points", 8) for r in records)
    coverage = (100.0 * len(fitted) / len(records)) if records else 0.0
    c1, c2, c3, c4 = st.columns(4)
    c1.metric("Stem candidates", f"{len(records):,}")
    c2.metric("DBH measured", f"{len(fitted):,}")
    c3.metric("Unmeasurable / rejected", f"{failed:,}")
    c4.metric("DBH fit coverage", f"{coverage:.1f}%")
    st.caption(
        f"{band_supported:,} of {len(records):,} stem candidates met the minimum breast-height "
        "return count. Coverage is the share of stem candidates with accepted DBH fits; stem "
        "candidates come from a separate pass and are not one-to-one IDs for canopy clusters."
    )
    if not fitted:
        st.warning(
            "No DBH passed the stem checks. Failed candidates remain in the table and CSV with "
            "their rejection reasons; this airborne cloud may not contain enough trunk returns "
            "near breast height."
        )
    if warning := _airborne_stem_warning(records):
        st.error(warning)
    df = pd.DataFrame([r.to_row(units.unit) for r in records])
    columns = [
        c for c in (
            "tree_id", "status", "x", "y", "dbh", "dbh_cm", "dbh_in", "ci_low", "ci_high",
            "n_band_points", "arc_coverage", "inlier_ratio", "message",
        ) if c in df
    ]
    st.dataframe(df[columns], hide_index=True, width="stretch")
    if failed and "message" in df:
        rejected = [i for i, record in enumerate(records) if not record.fitted]
        reasons = df.loc[rejected, "message"]
        common = reasons[reasons.astype(str).str.strip().ne("")].value_counts().head(3)
        if not common.empty:
            st.caption("Most common DBH rejection reasons: " + "; ".join(
                f"{count}× {reason}" for reason, count in common.items()
            ))
    st.download_button(
        "Download stem calculations CSV",
        df[columns].to_csv(index=False),
        "stem_calculations.csv",
        "text/csv",
    )


def _airborne_deliverables(
    seg: dict, gp: inv.GroundParams, sp: inv.SegmentParams, fp: FitParams, units: DisplayUnits
):
    """Build a complete, reproducible airborne run bundle without implying canopy/stem ID matches."""
    import yaml

    crowns = measure_crowns(seg)
    canopy_df = crown_csv(crown_table(crowns, units), units)
    stem_records = seg.get("stem_records") or []
    stem_df = pd.DataFrame([r.to_row(units.unit) for r in stem_records])
    fit_count = sum(r.fitted for r in stem_records)
    band_min = fp.min_band_points
    band_count = sum(r.n_band_points >= band_min for r in stem_records)
    summary = {
        "run_id": seg.get("run_id"),
        "software_version": app_version(),
        "source": seg.get("source", ""),
        "created_local": time.strftime("%Y-%m-%dT%H:%M:%S%z"),
        "input_points_processed": int(seg.get("n_points", 0)),
        "coordinate_units": units.unit,
        "crs": seg.get("crs"),
        "mode": "airborne canopy screening with separate stem/DBH pass",
        "canopy_candidates": len(canopy_df),
        "stem_candidates": len(stem_records),
        "dbh_measured": fit_count,
        "dbh_unmeasurable_or_rejected": len(stem_records) - fit_count,
        "dbh_fit_coverage_percent": round(100.0 * fit_count / len(stem_records), 2) if stem_records else None,
        "stem_candidates_with_minimum_breast_height_returns": band_count,
        "stem_pass_error": seg.get("stem_error") or None,
        "stem_warning": _airborne_stem_warning(stem_records),
        "warning": "Canopy candidates and stem candidates are generated separately; their IDs do not identify the same trees.",
    }
    settings = {
        "profile": st.session_state.get("profile", site_profiles.DEFAULT),
        "ground": asdict(gp),
        "canopy_segmentation": asdict(sp),
        "stem_segmentation": asdict(seg.get("stem_sp") or inv.SegmentParams()),
        "fit": fp.to_dict(),
        "tiling": {
            "automatic": bool(seg.get("auto_tiled")),
            "tile_size_m": seg.get("tile_size"),
            "overlap_m": seg.get("tile_overlap"),
            "tile_count": seg.get("tile_count"),
            "skipped_tiles": seg.get("skipped_tiles", 0),
        },
    }
    entries = {
        "canopy_candidates.csv": canopy_df.to_csv(index=False),
        "stem_calculations.csv": stem_df.to_csv(index=False),
        "run_summary.json": json.dumps(summary, indent=2, default=str),
        "inventory.yaml": yaml.safe_dump(settings, sort_keys=False),
    }
    ctx = inv.context_for(
        seg.get("source", ""), fp, units=units.unit, crs=seg.get("crs"), crs_wkt=seg.get("crs_wkt"),
        ground=gp,
    )

    def build() -> dict[str, bytes]:
        """All files. Drawing thousands of trees takes seconds, so this waits for the click."""
        files = {name: text.encode("utf-8") for name, text in entries.items()}
        return files | bundle_drawings(stem_records, crowns, ctx)

    return build, summary


def airborne_results_save_panel(
    seg: dict, gp: inv.GroundParams, sp: inv.SegmentParams, fp: FitParams, units: DisplayUnits
) -> None:
    """Offer a single portable download and a folder export for both airborne result tables."""
    build, summary = _airborne_deliverables(seg, gp, sp, fp, units)
    st.subheader("Complete airborne run deliverables")
    st.caption(
        "The bundle contains canopy candidates and every stem/DBH fit attempt (including failures) "
        "as CSV, the measured stems and the crowns as DXF drawings (`stems.dxf`, "
        "`canopy_candidates.dxf`; rejected stems are in the CSV only), a coverage summary, "
        "and the settings used for this run."
    )

    def archive() -> bytes:
        import zipfile

        buffer = io.BytesIO()
        with zipfile.ZipFile(buffer, "w", compression=zipfile.ZIP_DEFLATED) as zf:
            for filename, content in build().items():
                zf.writestr(filename, content)
        return buffer.getvalue()

    st.download_button(
        "Download complete run bundle (ZIP)", archive,
        f"airborne_run_{seg.get('run_id', 'results')}.zip", "application/zip",
        type="primary", on_click="ignore",
    )
    with st.expander("Save all deliverables to a folder", expanded=False):
        folder = browse("output", mode="dir", pref_key="last_output_dir")
        default_name = (Path(seg.get("input_path") or "airborne_run").stem + "_inventory")
        name = st.text_input("New subfolder for this run", default_name, key="airborne_output_name")
        if st.button("Save complete run", disabled=not folder or not name.strip(), key="save_airborne_run"):
            out = Path(folder) / name.strip()
            try:
                if out.exists() and any(out.iterdir()):
                    st.error(f"`{out}` already contains files. Choose a new subfolder to avoid overwriting a prior run.")
                else:
                    out.mkdir(parents=True, exist_ok=True)
                    with st.spinner("writing the tables and drawings…"):
                        for filename, content in build().items():
                            (out / filename).write_bytes(content)
                    save_pref("last_output_dir", str(folder))
                    st.success(f"Saved all deliverables to `{out}`")
                    logger.info(f"app: saved airborne run bundle {summary['run_id']} to {out}")
            except OSError as exc:
                fail("Saving airborne results", exc)


def airborne_page(seg: dict, fp: FitParams, units: DisplayUnits) -> None:
    """Everything below the sidebar for an airborne run."""
    if seg.get("auto_tiled"):
        st.info(
            f"Automatically screened and merged {seg.get('tile_count', 0)} overlapping tiles "
            f"({seg.get('skipped_tiles', 0)} empty tiles skipped). "
            "Candidates are assigned by their XY center and near-identical results within "
            "1.5 m across tile seams are merged."
        )
    canopy_screen_panel(seg, units)
    stem_results_panel(seg, units)
    airborne_results_save_panel(seg, seg["gp"], seg["sp"], fp, units)
    if not seg.get("auto_tiled"):
        st.info(
            "For tuning, start with a small representative crop containing a few known trees. "
            "Compare canopy locations and DBH coverage with field measurements, save that run "
            "bundle, then use the recorded settings for the full dataset."
        )
