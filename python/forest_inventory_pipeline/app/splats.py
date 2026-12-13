"""LiDAR-initialized 3D Gaussian splats for visual QA/QC in the Tree detail tab."""

from __future__ import annotations

import numpy as np
import plotly.graph_objects as go


def compute_gaussian_splats(
    points: np.ndarray,
    voxel_size: float = 0.10,
    max_splats: int = 120,
    min_points: int = 4,
) -> list[tuple[np.ndarray, np.ndarray, np.ndarray]]:
    """
    Fit oriented 3D Gaussians (mean, radii, rotation_matrix) to voxelized LiDAR points.

    Used strictly as a visual QA/QC overlay (never for DBH measurement).
    """
    pts = np.asarray(points, dtype=float)
    if len(pts) < min_points:
        return []
    keys = np.floor(pts / voxel_size).astype(np.int64)
    _, inverse, counts = np.unique(keys, axis=0, return_inverse=True, return_counts=True)
    inverse = inverse.ravel()
    valid = np.flatnonzero(counts >= min_points)
    if len(valid) == 0:
        return []
    # Keep the densest voxels up to max_splats for smooth browser rendering
    if len(valid) > max_splats:
        order = np.argsort(-counts[valid])[:max_splats]
        valid = valid[order]

    splats: list[tuple[np.ndarray, np.ndarray, np.ndarray]] = []
    min_std = 0.015
    max_std = 0.5 * voxel_size * 1.5
    for vid in valid:
        sub = pts[inverse == vid]
        mu = sub.mean(axis=0)
        centered = sub - mu
        cov = (centered.T @ centered) / len(sub)
        evals, evecs = np.linalg.eigh(cov)
        radii = np.clip(2.0 * np.sqrt(np.maximum(evals, 0.0)), min_std, max_std)
        splats.append((mu, radii, evecs))
    return splats


def plot_tree_splats_3d(rec, U, voxel_size: float = 0.10) -> go.Figure:
    """Render LiDAR-initialized 3D Gaussian splats + fitted DBH ring for visual QA/QC."""
    fig = go.Figure()
    if rec.points is None or len(rec.points) == 0:
        fig.update_layout(title="No points available for splat view", height=420)
        return fig

    splats = compute_gaussian_splats(rec.points, voxel_size=voxel_size)
    # Unit sphere mesh (low-poly for fast 3D rendering)
    u = np.linspace(0, 2 * np.pi, 10)
    v = np.linspace(0, np.pi, 7)
    sx = np.outer(np.cos(u), np.sin(v)).ravel()
    sy = np.outer(np.sin(u), np.sin(v)).ravel()
    sz = np.outer(np.ones_like(u), np.cos(v)).ravel()
    sphere = np.vstack([sx, sy, sz])  # (3, M)

    # Build triangle indices for the grid
    nu, nv = len(u), len(v)
    i_idx, j_idx, k_idx = [], [], []
    for a in range(nu - 1):
        for b in range(nv - 1):
            p0 = a * nv + b
            p1 = (a + 1) * nv + b
            p2 = (a + 1) * nv + (b + 1)
            p3 = a * nv + (b + 1)
            i_idx.extend([p0, p0])
            j_idx.extend([p1, p2])
            k_idx.extend([p2, p3])

    all_x, all_y, all_z = [], [], []
    all_i, all_j, all_k = [], [], []
    offset = 0
    n_verts = sphere.shape[1]
    for mu, radii, rot in splats:
        verts = (rot @ (radii[:, None] * sphere)).T + mu
        all_x.append(U.L(verts[:, 0]))
        all_y.append(U.L(verts[:, 1]))
        all_z.append(U.L(verts[:, 2]))
        all_i.extend([idx + offset for idx in i_idx])
        all_j.extend([idx + offset for idx in j_idx])
        all_k.extend([idx + offset for idx in k_idx])
        offset += n_verts

    if all_x:
        fig.add_trace(
            go.Mesh3d(
                x=np.concatenate(all_x),
                y=np.concatenate(all_y),
                z=np.concatenate(all_z),
                i=all_i,
                j=all_j,
                k=all_k,
                color="#2ca02c",
                opacity=0.35,
                name=f"Gaussian splats ({len(splats)})",
                flatshading=True,
            )
        )

    if rec.fitted:
        ang = np.linspace(0, 2 * np.pi, 60)
        r = U.L(rec.dbh / 2.0)
        cx, cy, cz = U.L(rec.x), U.L(rec.y), U.L(rec.breast_height)
        fig.add_trace(
            go.Scatter3d(
                x=cx + r * np.cos(ang),
                y=cy + r * np.sin(ang),
                z=np.full_like(ang, cz),
                mode="lines",
                line=dict(color="#d62728", width=6),
                name="Fitted DBH ring",
            )
        )

    fig.update_layout(
        title=f"Tree {rec.tree_id} · 3D Gaussian Splats (QA/QC only)",
        height=440,
        margin=dict(l=0, r=0, t=35, b=0),
        scene=dict(
            xaxis_title=f"x ({U.ul})",
            yaxis_title=f"y ({U.ul})",
            zaxis_title=f"height ({U.ul})",
            aspectmode="data",
        ),
    )
    return fig
