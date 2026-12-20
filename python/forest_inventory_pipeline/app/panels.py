"""Calibration and log panels extracted from streamlit_app.py."""

from __future__ import annotations

import io

import pandas as pd
import streamlit as st

from forest_inventory_pipeline.calibration import _to_metres, calibrate
from forest_inventory_pipeline.plugins import registry
from forest_inventory_pipeline.traits.dbh.robust_fit import FitParams


def calibration_panel(records, fp: FitParams, fail_fn) -> None:
    st.subheader("Calibrate the systematic uncertainty")
    st.markdown(
        "Upload field measurements (CSV with columns **x, y, dbh** in the same coordinate frame). "
        "Residuals not explained by each tree's statistical error become the *systematic uncertainty* — "
        "the CI then reaches its nominal coverage on data like yours."
    )
    c1, c2 = st.columns(2)
    f = c1.file_uploader("Reference CSV", type=["csv"], key="calib_csv")
    unit = c2.selectbox("Reference DBH unit", ["auto", "cm", "m"])
    maxd = c2.slider("Max position mismatch (m)", 0.1, 3.0, 0.5, 0.1)
    if f is None:
        return
    try:
        ref_df = pd.read_csv(io.BytesIO(f.getvalue()))
        ref_df.columns = [c.strip().lower() for c in ref_df.columns]
        missing = [c for c in ("x", "y", "dbh") if c not in ref_df]
        if missing:
            st.error(f"Reference CSV is missing column(s) {missing}; found {list(ref_df.columns)}")
            return
        ref = _to_metres(ref_df[["x", "y", "dbh"]].to_numpy(float), unit)
        res = calibrate(records, ref, fp.model_sd, maxd, current_dbh_offset=fp.dbh_offset)
    except Exception as exc:
        fail_fn("calibration", exc)
        return
    m = st.columns(4)
    m[0].metric("Matched", f"{res.n_matched} / {res.n_reference}")
    m[1].metric("Bias", f"{res.bias * 100:+.2f} cm")
    m[2].metric("RMSE", f"{res.rmse * 100:.2f} cm")
    m[3].metric("Current CI coverage", f"{res.coverage:.0%}", help=f"target {fp.confidence:.0%}")
    st.info(
        f"Suggested systematic uncertainty: **{res.model_sd * 100:.2f} cm** (currently {fp.model_sd * 100:.2f} cm)."
    )
    if st.button("Apply suggested value", type="primary"):
        st.session_state["model_sd_cm"] = round(min(res.model_sd * 100, 5.0), 2)
        st.rerun()

    st.subheader("DBH offset")
    if res.bias_grows_with_dbh:
        st.warning(
            f"The error grows with tree size ({res.bias_per_10cm * 100:+.2f} cm per 10 cm of DBH). "
            "A constant offset would over-correct small trees and under-correct big ones: check "
            "the breast height, the ground and the units first."
        )
    elif not res.bias_significant:
        st.info(
            f"The bias ({res.bias * 100:+.2f} cm) is within the noise (± {2 * res.bias_se * 100:.2f} "
            "cm): no DBH offset needed."
        )
    else:
        st.info(
            f"Scanned DBH is on average {res.bias * 100:+.2f} cm (± {res.bias_se * 100:.2f}) off the "
            f"tape. Suggested DBH offset: **{res.suggested_dbh_offset * 100:+.1f} cm** (currently "
            f"{fp.dbh_offset * 100:+.1f} cm)."
            + (" The full correction is beyond the ± 2 cm limit: check the breast height, the "
               "ground and the units first." if res.offset_capped else "")
        )
        if st.button("Apply suggested DBH offset", type="primary"):
            st.session_state["dbh_offset_d"] = round(res.suggested_dbh_offset * 100, 1)
            st.rerun()


def log_panel(log_file) -> None:
    st.caption(f"Log file: `{log_file}`")
    try:
        lines = log_file.read_text(encoding="utf-8", errors="replace").splitlines()[-300:]
    except FileNotFoundError:
        lines = ["(no log yet)"]
    level = st.segmented_control("Show", ["all", "warnings+", "errors"], default="all") or "all"
    if level == "warnings+":
        lines = [ln for ln in lines if "WARNING" in ln or "ERROR" in ln]
    elif level == "errors":
        lines = [ln for ln in lines if "ERROR" in ln]
    st.code("\n".join(lines[-200:]) or "(nothing at this level)", language="log")
    if registry.load_errors:
        st.warning(
            "Plugins that failed to load:\n\n"
            + "\n".join(f"- `{k}`: {v}" for k, v in registry.load_errors.items())
        )
