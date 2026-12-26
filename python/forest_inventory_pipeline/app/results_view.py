"""Tree result table conversions and Plotly views for the Streamlit application."""

from __future__ import annotations

import numpy as np
import pandas as pd
import plotly.graph_objects as go
import streamlit as st

from forest_inventory_pipeline.app.styles import (
    CATEGORY_STYLE, NOT_MEASURED, SERIES_ESTIMATE, SERIES_TRUTH, STATUS_STYLE,
    DisplayUnits, map_category,
)
from forest_inventory_pipeline.records import STATUS_CANOPY, STATUS_FAILED, STATUS_OK, STATUS_WARNING
from forest_inventory_pipeline.traits.dbh.robust_fit import FitParams, band_points, residuals


def records_frame(records, units: DisplayUnits) -> pd.DataFrame:
    df = pd.DataFrame([r.to_row() for r in records])
    if df.empty:
        return df
    for c in ("dbh", "ci_low", "ci_high", "dbh_se"):
        df[c + "_d"] = units.D(df[c])
    return df


def to_display(df: pd.DataFrame, units: DisplayUnits) -> pd.DataFrame:
    """Scale coordinates/elevations from metres to the display unit (after truth matching)."""
    df = df.copy()
    for c in ("x", "y", "ground_z", "bh_elevation", "true_ground_z"):
        if c in df:
            df[c] = units.L(df[c])
    return df


def match_truth(df: pd.DataFrame, truth: list[dict] | None, units: DisplayUnits) -> pd.DataFrame:
    if not truth or df.empty:
        return df
    T = np.array([[t["x"], t["y"], t["dbh"], t["ground_z"]] for t in truth])
    d = np.hypot(
        T[:, 0][None] - df["x"].to_numpy()[:, None], T[:, 1][None] - df["y"].to_numpy()[:, None]
    )
    j = d.argmin(1)
    ok = d[np.arange(len(df)), j] < 0.5
    df = df.copy()
    df["true_dbh_d"] = np.where(ok, units.D(T[j, 2]), np.nan)
    df["true_ground_z"] = np.where(ok, T[j, 3], np.nan)
    df["covered"] = (df["true_dbh_d"] >= df["ci_low_d"]) & (df["true_dbh_d"] <= df["ci_high_d"])
    return df


def summary_row(df: pd.DataFrame, extent: np.ndarray, truth, units: DisplayUnits):
    fitted = df[~df.status.isin(NOT_MEASURED)]
    area_ha = max(extent[0] * extent[1], 1e-9) / 10_000
    ba = float(np.sum(np.pi * (fitted.dbh / 2) ** 2))
    cols = st.columns(5 if truth else 4)
    cols[0].metric(
        "Trees fitted",
        f"{len(fitted)} / {len(df)}",
        help=f"{(df.status == STATUS_OK).sum()} ok, {(df.status == STATUS_WARNING).sum()} with warnings, {(df.status == STATUS_CANOPY).sum()} from the canopy only (DBH not measured), {(df.status == STATUS_FAILED).sum()} failed",
    )
    cols[1].metric("Mean DBH", f"{fitted.dbh_d.mean():.1f} {units.dl}" if len(fitted) else "—")
    cols[2].metric(
        "Basal area",
        f"{units.BA(ba / area_ha):.1f} {units.al}",
        help=f"{ba:.2f} m² over the {area_ha:.2f} ha bounding box",
    )
    cols[3].metric(
        "Median CI width",
        f"±{(fitted.ci_high_d - fitted.ci_low_d).median() / 2:.2f} {units.dl}" if len(fitted) else "—",
    )
    if truth:
        m = fitted.dropna(subset=["true_dbh_d"])
        if len(m):
            rmse = float(np.sqrt(np.mean((m.dbh_d - m.true_dbh_d) ** 2)))
            cols[4].metric(
                "vs truth",
                f"RMSE {rmse:.2f} {units.dl}",
                f"CI coverage {m.covered.mean():.0%}",
                delta_color="off",
                help=f"{len(m)} of {len(truth)} true trees matched",
            )


MIN_MARKER_PX = 5  # the smallest a scaled-down marker may get, so it stays visible and clickable


def _marker_size(size, style):
    """Marker diameter in px, shrunk by the category's ``size_scale`` (trees) but not below 5."""
    scale = style.get("size_scale", 1.0)
    return size if scale == 1.0 else np.maximum(np.asarray(size, dtype=float) * scale, MIN_MARKER_PX)


def _status_legend_traces(fig, df, x, y, sizes=None, hover=None):
    cat = map_category(df)
    for key, style in CATEGORY_STYLE.items():
        sub = df[cat == key]
        if sub.empty:
            continue
        size = _marker_size(sizes(sub) if sizes else 10, style)
        rim = style.get("rim")
        fig.add_trace(
            go.Scatter(
                x=sub[x],
                y=sub[y],
                mode="markers",
                name=style["label"],
                marker=dict(
                    color=style["color"],
                    symbol=style["symbol"],
                    size=size,
                    opacity=1 if rim else None,  # else 0.7: black would look grey
                    line=dict(width=1 if rim else 2, color=rim or "rgba(252,252,251,0.9)"),
                    sizemode="diameter",
                ),
                customdata=sub[["tree_id"]].to_numpy(),
                hovertemplate=hover(sub) if hover else None,
                text=sub["hover"] if "hover" in sub else None,
            )
        )


def scale_markers(fig: go.Figure, scale: float) -> go.Figure:
    """Every symbol of a map ``scale`` times as large (on screen only)."""
    if scale != 1.0:
        for t in fig.data:
            size = np.asarray(t.marker.size, dtype=float) * scale
            t.marker.size = float(size) if size.ndim == 0 else size
    return fig


def plot_map(df: pd.DataFrame, truth, units: DisplayUnits, scale: float = 1.0):
    fig = go.Figure()
    d = df.copy()
    d["hover"] = [
        f"<b>Tree {r.tree_id}</b> · {STATUS_STYLE[r.status]['label']}<br>"
        + (
            f"DBH {'at least ' if str(r.dbh_method).startswith('visible width') else ''}"
            f"{r.dbh_d:.1f} {units.dl} [{r.ci_low_d:.1f}–{r.ci_high_d:.1f}]<br>"
            if r.status not in NOT_MEASURED
            else (
                f"DBH roughly {r.dbh_d:.0f} {units.dl} [{r.ci_low_d:.0f}–{r.ci_high_d:.0f}], "
                "estimated from the crown<br>"
                if r.status == STATUS_CANOPY and np.isfinite(r.dbh_d)
                else ""
            )
            + f"{r.message}<br>"
        )
        + f"x {r.x:.2f} · y {r.y:.2f}<br>ground {r.ground_z:.2f} {units.ul} · DBH plane {r.bh_elevation:.2f} {units.ul}"
        + (
            f"<br>{r.arc_coverage:.0%} of the trunk's outline seen, "
            f"{r.inlier_ratio:.0%} of points on the trunk<br>{r.message}".replace("%", " %", 2)
            if r.status == STATUS_WARNING
            else ""
        )
        for r in d.itertuples()
    ]
    _status_legend_traces(
        fig,
        d,
        "x",
        "y",
        sizes=lambda s: np.clip(
            20 if (s.status == STATUS_CANOPY).all() else np.nan_to_num(s.dbh * 40, nan=8), 8, 40
        ),
        hover=lambda s: "%{text}<extra></extra>",
    )
    if truth:
        T = pd.DataFrame(truth)
        fig.add_trace(
            go.Scatter(
                x=units.L(T.x),
                y=units.L(T.y),
                mode="markers",
                name="true stem (demo)",
                marker=dict(
                    symbol="circle-open",
                    size=np.clip(T.dbh * 40, 8, 40),
                    color=SERIES_TRUTH,
                    line=dict(width=2),
                ),
                hovertemplate=f"true DBH %{{customdata:.1f}} {units.dl}<extra></extra>",
                customdata=units.D(T.dbh),
            )
        )
    fig.update_layout(
        height=560,
        margin=dict(l=10, r=10, t=30, b=10),
        legend=dict(orientation="h", y=1.06),
        xaxis_title=f"x ({units.ul})",
        yaxis_title=f"y ({units.ul})",
        hovermode="closest",
        clickmode="event+select",
    )
    fig.update_yaxes(scaleanchor="x", scaleratio=1)
    return scale_markers(fig, scale)


def plot_dbh_ci(df: pd.DataFrame, truth, units: DisplayUnits):
    d = df[~df.status.isin(NOT_MEASURED)].sort_values("dbh_d")
    d = d.assign(rank=np.arange(len(d)))
    fig = go.Figure()
    cat = map_category(d)
    for key, style in CATEGORY_STYLE.items():
        sub = d[cat == key]
        if sub.empty:
            continue
        fig.add_trace(
            go.Scatter(
                x=sub["rank"],
                y=sub.dbh_d,
                mode="markers",
                name=style["label"],
                marker=dict(color=style["color"], symbol=style["symbol"], size=9),
                error_y=dict(
                    type="data",
                    symmetric=False,
                    array=sub.ci_high_d - sub.dbh_d,
                    arrayminus=sub.dbh_d - sub.ci_low_d,
                    thickness=2,
                    width=4,
                    color=style["color"],
                ),
                customdata=np.c_[sub.tree_id, sub.ci_low_d, sub.ci_high_d],
                hovertemplate=f"Tree %{{customdata[0]}}<br>DBH %{{y:.2f}} {units.dl}<br>CI %{{customdata[1]:.2f}}–%{{customdata[2]:.2f}} {units.dl}<extra></extra>",
            )
        )
    if truth and "true_dbh_d" in d:
        fig.add_trace(
            go.Scatter(
                x=d["rank"],
                y=d.true_dbh_d,
                mode="markers",
                name="true DBH (demo)",
                marker=dict(symbol="line-ew-open", size=14, color=SERIES_TRUTH, line=dict(width=2)),
                hovertemplate=f"true %{{y:.2f}} {units.dl}<extra></extra>",
            )
        )
    fig.update_layout(
        height=360,
        margin=dict(l=10, r=10, t=30, b=10),
        legend=dict(orientation="h", y=1.1),
        xaxis_title="trees, sorted by DBH",
        yaxis_title=f"DBH ({units.dl})",
        hovermode="closest",
    )
    fig.update_xaxes(showticklabels=False)
    return fig


def plot_tree_slice(rec, fp: FitParams, units: DisplayUnits):
    pts = rec.points
    band = band_points(pts, fp)
    fig = go.Figure()
    if rec.fitted:
        theta = np.array(
            [rec.x, rec.y, rec.axis[0] / rec.axis[2], rec.axis[1] / rec.axis[2], rec.dbh / 2]
        )
        e = residuals(theta, band, fp.breast_height)
        inl = np.abs(e) < fp.inlier_tolerance
    else:
        inl = np.zeros(len(band), dtype=bool)
    for mask, name, color in (
        (inl, "inlier points", SERIES_ESTIMATE),
        (~inl, "outliers / clutter", "#9a9990"),
    ):
        if mask.any():
            fig.add_trace(
                go.Scattergl(
                    x=units.L(band[mask, 0]),
                    y=units.L(band[mask, 1]),
                    mode="markers",
                    name=name,
                    marker=dict(size=3, color=color, opacity=0.6),
                    hoverinfo="skip",
                )
            )
    if rec.fitted:
        t = np.linspace(0, 2 * np.pi, 200)
        for r, name, dash, width in (
            (rec.dbh / 2, f"DBH {units.D(rec.dbh):.2f} {units.dl}", "solid", 2),
            (rec.ci_low / 2, f"CI low {units.D(rec.ci_low):.2f}", "dash", 1.5),
            (rec.ci_high / 2, f"CI high {units.D(rec.ci_high):.2f}", "dash", 1.5),
        ):
            fig.add_trace(
                go.Scatter(
                    x=units.L(rec.x + r * np.cos(t)),
                    y=units.L(rec.y + r * np.sin(t)),
                    mode="lines",
                    name=name,
                    line=dict(color=STATUS_STYLE[rec.status]["color"], dash=dash, width=width),
                    hoverinfo="skip",
                )
            )
    fig.update_layout(
        height=420,
        margin=dict(l=10, r=10, t=30, b=10),
        legend=dict(orientation="h", y=1.12),
        xaxis_title=f"x ({units.ul})",
        yaxis_title=f"y ({units.ul})",
        title=dict(text=f"Breast-height band ({len(band)} points)", font=dict(size=13)),
    )
    fig.update_yaxes(scaleanchor="x", scaleratio=1)
    return fig


def plot_tree_3d(rec, fp: FitParams, units: DisplayUnits, max_points: int = 15000):
    pts = rec.points
    if len(pts) > max_points:
        pts = pts[np.random.default_rng(0).choice(len(pts), max_points, replace=False)]
    in_band = np.abs(pts[:, 2] - fp.breast_height) <= fp.band_half_width
    fig = go.Figure()
    fig.add_trace(
        go.Scatter3d(
            x=units.L(pts[~in_band, 0]),
            y=units.L(pts[~in_band, 1]),
            z=units.L(pts[~in_band, 2]),
            mode="markers",
            name="tree points",
            marker=dict(size=1.5, color="#9a9990"),
            hoverinfo="skip",
        )
    )
    fig.add_trace(
        go.Scatter3d(
            x=units.L(pts[in_band, 0]),
            y=units.L(pts[in_band, 1]),
            z=units.L(pts[in_band, 2]),
            mode="markers",
            name="DBH band",
            marker=dict(size=2, color=SERIES_ESTIMATE),
            hoverinfo="skip",
        )
    )
    if rec.fitted:
        t = np.linspace(0, 2 * np.pi, 60)
        ax = np.array(rec.axis)
        ref = np.array([1.0, 0, 0]) if abs(ax[0]) < 0.9 else np.array([0, 1.0, 0])
        u1 = np.cross(ax, ref)
        u1 /= np.linalg.norm(u1)
        u2 = np.cross(ax, u1)
        c0 = np.array([rec.x, rec.y, fp.breast_height])
        for h in (-fp.band_half_width, 0.0, fp.band_half_width):
            c = c0 + ax * (h / ax[2])
            ring = c[None] + rec.dbh / 2 * (np.cos(t)[:, None] * u1 + np.sin(t)[:, None] * u2)
            fig.add_trace(
                go.Scatter3d(
                    x=units.L(ring[:, 0]),
                    y=units.L(ring[:, 1]),
                    z=units.L(ring[:, 2]),
                    mode="lines",
                    showlegend=h == 0.0,
                    name="fitted cylinder",
                    line=dict(color=STATUS_STYLE[rec.status]["color"], width=5),
                    hoverinfo="skip",
                )
            )
    fig.update_layout(
        height=420,
        margin=dict(l=0, r=0, t=30, b=0),
        legend=dict(orientation="h", y=1.08),
        scene=dict(aspectmode="data", zaxis_title=f"height above ground ({units.ul})"),
    )
    return fig


