// Trunk detection: a JavaScript port of this project's Python pipeline, run in a Web Worker.
// Python sources: inventory.py (ground, slice, split, records), cluster/ + cpp/quickshift
// (Quickshift++), traits/dbh/robust_fit.py (stem fit, trunk checks), structures.py (roof, column).
// Differences are listed in README.md; tests/inventory/test_rover_simulation.py compares both.
"use strict";

const DEFAULTS = {
  ground: { cloth_resolution: 0.5, class_threshold: 0.5, rigidness: 3, time_step: 0.65, iterations: 500, refine_tolerance: 0.15, refine_cell: 1.0, idw_k: 5 },
  segment: { k: 150, beta: 0.5, voxel_size: 0.15, min_z: 1.0, max_z: 4.0, min_tree_points: 50, lower_trunk_cores: false },
  fit: {
    breast_height: 1.3, band_half_width: 0.25, min_band_points: 30, ransac_iterations: 2000, inlier_tolerance: 0.02,
    min_radius: 0.025, max_radius: 0.75, max_tilt_deg: 22.5, lsq_iterations: 50, kernel_scale: 0.03, confidence: 0.95,
    model_sd: 0.005, dbh_offset: 0, n_sectors: 12, min_arc_coverage: 0.4, ovality_sd: 0.03, complete_partial_stems: false,
    max_band_half_width: 0.75, full_height_taper: false, follow_shaft: true, rain_retry: false, rain_cutoff_deg: 65, reject_non_stems: true, min_stem_dominance: 0.5,
    min_stem_continuity: 0.8, max_interior_fraction: 0.2, stem_check_top: 2.5, crown_slice_dominance: 0.35,
    min_top_above_breast_height: 1.0, min_dbh: 0, min_surface_density: 600, sparse_trunk_min_dbh: 0.3, adaptive_surface_density: false,
    min_trunk_inlier_ratio: 0.2, min_fit_arc_coverage: 0.25, one_sided_arc: 0.45, min_one_sided_inlier_ratio: 0.35,
    reject_roof_posts: true, ground_check_tolerance: 0.5, correct_ground_offset: false, trunk_ground_ring: true, reject_posts: true, post_max_dbh: 0.2, reject_walls: true, detect_root_flare: true, pole_action: "flag", pole_min_top: 4.0,
    short_action: "flag", short_max_top: 3.6, short_min_dbh: 0.3, flag_max_crown_share: 0.2, roof_layer_fraction: 0.2,
    roof_min_span: 0.3, complete_target_coverage: 0.85, max_relative_ci_width: 0.25, min_inlier_ratio: 0.3,
    split_stems: true, stem_gap: 0.15, seed: 0,
  },
};

// ------------------------------------------------------------------ small numerics
class FitError extends Error {}
const clamp = (v, a, b) => (v < a ? a : v > b ? b : v);
const pct = (f) => `${Math.round(f * 100)}%`;
function rngOf(...seeds) {
  let s = 0x9e3779b9;
  for (const v of seeds) s = Math.imul(s ^ (v + 0x7f4a7c15), 0x85ebca6b) >>> 0;
  return () => {
    s = (s + 0x6d2b79f5) >>> 0;
    let t = Math.imul(s ^ (s >>> 15), 1 | s);
    t = (t + Math.imul(t ^ (t >>> 7), 61 | t)) ^ t;
    return ((t ^ (t >>> 14)) >>> 0) / 4294967296;
  };
}
function percentileSorted(a, q) {
  if (!a.length) return NaN;
  const p = (a.length - 1) * q / 100, i = Math.floor(p);
  return i + 1 < a.length ? a[i] + (a[i + 1] - a[i]) * (p - i) : a[i];
}
const percentile = (a, q) => percentileSorted(Float64Array.from(a).sort(), q);
function solve(A, b) { // Gaussian elimination; A is an array of rows (copied)
  const n = b.length, M = A.map((r, i) => [...r, b[i]]);
  for (let c = 0; c < n; c++) {
    let p = c;
    for (let r = c + 1; r < n; r++) if (Math.abs(M[r][c]) > Math.abs(M[p][c])) p = r;
    if (Math.abs(M[p][c]) < 1e-300) return null;
    [M[c], M[p]] = [M[p], M[c]];
    for (let r = 0; r < n; r++) {
      if (r === c) continue;
      const f = M[r][c] / M[c][c];
      if (f) for (let k = c; k <= n; k++) M[r][k] -= f * M[c][k];
    }
  }
  return M.map((r, i) => r[n] / r[i]);
}
function lgamma(x) {
  const g = [76.18009172947146, -86.50532032941677, 24.01409824083091, -1.231739572450155, 0.1208650973866179e-2, -0.5395239384953e-5];
  let y = x, t = x + 5.5, s = 1.000000000190015;
  t -= (x + 0.5) * Math.log(t);
  for (const c of g) s += c / ++y;
  return -t + Math.log(2.5066282746310005 * s / x);
}
function betai(a, b, x) {
  if (x <= 0) return 0;
  if (x >= 1) return 1;
  const bt = Math.exp(lgamma(a + b) - lgamma(a) - lgamma(b) + a * Math.log(x) + b * Math.log(1 - x));
  const cf = (a, b, x) => {
    let c = 1, d = 1 / (1 - (a + b) * x / (a + 1)), h = d;
    for (let m = 1; m < 200; m++) {
      let aa = m * (b - m) * x / ((a + 2 * m - 1) * (a + 2 * m));
      d = 1 / (1 + aa * d); c = 1 + aa / c; h *= d * c;
      aa = -(a + m) * (a + b + m) * x / ((a + 2 * m) * (a + 2 * m + 1));
      d = 1 / (1 + aa * d); c = 1 + aa / c;
      h *= d * c;
      if (Math.abs(d * c - 1) < 1e-12) break;
    }
    return h;
  };
  return x < (a + 1) / (a + b + 2) ? bt * cf(a, b, x) / a : 1 - bt * cf(b, a, 1 - x) / b;
}
function tQuantile(p, df) { // p > 0.5
  let lo = 0, hi = 1e4;
  for (let i = 0; i < 90; i++) {
    const t = (lo + hi) / 2;
    if (1 - 0.5 * betai(df / 2, 0.5, df / (df + t * t)) < p) lo = t; else hi = t;
  }
  return (lo + hi) / 2;
}
const zQuantile = (p) => tQuantile(p, 1e7);

// ------------------------------------------------------------------ k-d tree (2D or 3D)
class KD {
  constructor(pts, dim, stride = 3, n = pts.length / stride) {
    this.p = pts; this.dim = dim; this.s = stride; this.n = n;
    const idx = (this.idx = new Int32Array(n));
    for (let i = 0; i < n; i++) idx[i] = i;
    this.ax = []; this.sp = []; this.L = []; this.R = []; this.lo = []; this.hi = [];
    if (n) this.build(0, n);
  }
  build(lo, hi) {
    const { p, s, dim, idx } = this, id = this.ax.length;
    this.lo.push(lo); this.hi.push(hi); this.ax.push(-1); this.sp.push(0); this.L.push(-1); this.R.push(-1);
    if (hi - lo <= 12) return id;
    let ax = 0, w = -1;
    for (let d = 0; d < dim; d++) {
      let a = Infinity, b = -Infinity;
      for (let i = lo; i < hi; i++) { const v = p[idx[i] * s + d]; if (v < a) a = v; if (v > b) b = v; }
      if (b - a > w) { w = b - a; ax = d; }
    }
    if (w <= 0) return id;
    const m = (lo + hi) >> 1;
    let l = lo, r = hi - 1;
    while (l < r) {
      const pv = p[idx[(l + r) >> 1] * s + ax];
      let i = l, j = r;
      while (i <= j) {
        while (p[idx[i] * s + ax] < pv) i++;
        while (p[idx[j] * s + ax] > pv) j--;
        if (i <= j) { const t = idx[i]; idx[i] = idx[j]; idx[j] = t; i++; j--; }
      }
      if (m <= j) r = j; else if (m >= i) l = i; else break;
    }
    this.ax[id] = ax; this.sp[id] = p[idx[m] * s + ax];
    const a = this.build(lo, m), b = this.build(m, hi);
    this.L[id] = a; this.R[id] = b;
    return id;
  }
  // k nearest, ascending; writes indices to oi and returns squared distances in od; count returned
  knn(q, k, oi, od, max2 = Infinity) {
    const { p, s, dim, idx } = this;
    let n = 0;
    const visit = (id, d2) => {
      if (d2 > (n < k ? max2 : od[0])) return;
      const ax = this.ax[id];
      if (ax < 0) {
        for (let i = this.lo[id]; i < this.hi[id]; i++) {
          const j = idx[i], o = j * s;
          let d = 0;
          for (let c = 0; c < dim; c++) { const e = p[o + c] - q[c]; d += e * e; }
          if (n < k) {
            if (d > max2) continue;
            let c = n++;
            while (c) { const u = (c - 1) >> 1; if (od[u] >= d) break; od[c] = od[u]; oi[c] = oi[u]; c = u; }
            od[c] = d; oi[c] = j;
          } else if (d < od[0]) this.down(oi, od, k, d, j);
        }
        return;
      }
      const e = q[ax] - this.sp[id], near = e < 0 ? this.L[id] : this.R[id];
      visit(near, d2);
      visit(near === this.L[id] ? this.R[id] : this.L[id], Math.max(d2, e * e));
    };
    if (this.n) visit(0, 0);
    for (let m = n - 1; m > 0; m--) { // heap sort
      const d = od[m], j = oi[m];
      od[m] = od[0]; oi[m] = oi[0];
      this.down(oi, od, m, d, j);
    }
    return n;
  }
  down(oi, od, k, d, j) {
    let c = 0;
    for (;;) {
      let l = 2 * c + 1;
      if (l >= k) break;
      if (l + 1 < k && od[l + 1] > od[l]) l++;
      if (od[l] <= d) break;
      od[c] = od[l]; oi[c] = oi[l]; c = l;
    }
    od[c] = d; oi[c] = j;
  }
  ball(q, r) {
    const { p, s, dim, idx } = this, out = [], r2 = r * r;
    const visit = (id) => {
      const ax = this.ax[id];
      if (ax < 0) {
        for (let i = this.lo[id]; i < this.hi[id]; i++) {
          const o = idx[i] * s;
          let d = 0;
          for (let c = 0; c < dim; c++) { const e = p[o + c] - q[c]; d += e * e; }
          if (d <= r2) out.push(idx[i]);
        }
        return;
      }
      const e = q[ax] - this.sp[id];
      if (e <= r) visit(this.L[id]);
      if (e >= -r) visit(this.R[id]);
    };
    if (this.n) visit(0);
    return out;
  }
}

// ------------------------------------------------------------------ ground: cloth simulation filter
function clothFilter(P, n, g) {
  const st = g.cloth_resolution;
  let x0 = Infinity, y0 = Infinity, x1 = -Infinity, y1 = -Infinity, top = -Infinity;
  for (let i = 0; i < n; i++) {
    const x = P[3 * i], y = P[3 * i + 1], z = -P[3 * i + 2]; // the cloud is turned upside down
    if (x < x0) x0 = x; if (x > x1) x1 = x; if (y < y0) y0 = y; if (y > y1) y1 = y; if (z > top) top = z;
  }
  const ox = x0 - 2 * st, oy = y0 - 2 * st;
  const W = Math.floor((x1 - x0) / st) + 4, H = Math.floor((y1 - y0) / st) + 4, N = W * H;
  const hv = new Float64Array(N).fill(-Infinity), dd = new Float64Array(N).fill(Infinity);
  for (let i = 0; i < n; i++) {
    const dx = P[3 * i] - ox, dy = P[3 * i + 1] - oy, c = (dx / st + 0.5) | 0, r = (dy / st + 0.5) | 0;
    if (c < 0 || r < 0 || c >= W || r >= H) continue;
    const d = (dx - c * st) ** 2 + (dy - r * st) ** 2, o = r * W + c;
    if (d < dd[o]) { dd[o] = d; hv[o] = -P[3 * i + 2]; }
  }
  // cells without a point take the nearest known height
  let q = [];
  for (let i = 0; i < N; i++) if (hv[i] > -Infinity) q.push(i);
  const seen = new Uint8Array(N);
  for (const i of q) seen[i] = 1;
  for (let h = 0; h < q.length; h++) {
    const i = q[h], c = i % W, r = (i / W) | 0;
    for (const [a, b] of [[1, 0], [-1, 0], [0, 1], [0, -1]]) {
      const cc = c + a, rr = r + b, j = rr * W + cc;
      if (cc < 0 || rr < 0 || cc >= W || rr >= H || seen[j]) continue;
      seen[j] = 1; hv[j] = hv[i]; q.push(j);
    }
  }
  const y = new Float64Array(N).fill(top + 0.05), old = y.slice(), fixed = new Uint8Array(N);
  const single = [0, 0.3, 0.51, 0.657][g.rigidness], double = [0, 0.3, 0.42, 0.468][g.rigidness];
  const ts2 = g.time_step ** 2, acc = -0.2 * ts2 * ts2, off = [];
  for (const d of [1, 2]) off.push([d, 0], [-d, 0], [0, d], [0, -d], [d, d], [-d, -d], [d, -d], [-d, d]);
  for (let it = 0; it < g.iterations; it++) {
    for (let i = 0; i < N; i++) if (!fixed[i]) { const t = y[i]; y[i] = t + (t - old[i]) * 0.99 + acc; old[i] = t; }
    for (let r = 0; r < H; r++) for (let c = 0; c < W; c++) {
      const i = r * W + c;
      for (let m = 0; m < 16; m++) {
        const cc = c + off[m][0], rr = r + off[m][1];
        if (cc < 0 || rr < 0 || cc >= W || rr >= H) continue;
        const j = rr * W + cc, e = y[j] - y[i];
        if (!fixed[i] && !fixed[j]) { y[i] += e * double; y[j] -= e * double; }
        else if (!fixed[i]) y[i] += e * single;
        else if (!fixed[j]) y[j] -= e * single;
      }
    }
    let mx = 0;
    for (let i = 0; i < N; i++) if (!fixed[i]) mx = Math.max(mx, Math.abs(old[i] - y[i]));
    for (let i = 0; i < N; i++) if (y[i] < hv[i]) { y[i] = hv[i]; fixed[i] = 1; }
    if (mx !== 0 && mx < 0.005) break;
  }
  const ground = new Uint8Array(n);
  for (let i = 0; i < n; i++) {
    const u = (P[3 * i] - ox) / st, v = (P[3 * i + 1] - oy) / st, c = Math.min(u | 0, W - 2), r = Math.min(v | 0, H - 2), a = u - c, b = v - r, o = r * W + c;
    const h = y[o] * (1 - a) * (1 - b) + y[o + W] * (1 - a) * b + y[o + W + 1] * a * b + y[o + 1] * a * (1 - b);
    ground[i] = Math.abs(h + P[3 * i + 2]) < g.class_threshold ? 1 : 0;
  }
  return ground;
}

function groundModel(P, n, g) {
  const flag = clothFilter(P, n, g);
  let x0 = Infinity, y0 = Infinity, X1 = -Infinity, Y1 = -Infinity;
  for (let i = 0; i < n; i++) {
    const x = P[3 * i], y = P[3 * i + 1];
    if (x < x0) x0 = x; if (x > X1) X1 = x; if (y < y0) y0 = y; if (y > Y1) Y1 = y;
  }
  // refine_ground: drop stem bases more than refine_tolerance above their cell's 10th percentile
  const cell = g.refine_cell, cw = Math.floor((X1 - x0) / cell) + 2, cells = new Map();
  let gx = Infinity, gy = Infinity; // the cells start at the first ground point
  for (let i = 0; i < n; i++) if (flag[i]) { if (P[3 * i] < gx) gx = P[3 * i]; if (P[3 * i + 1] < gy) gy = P[3 * i + 1]; }
  for (let i = 0; i < n; i++) if (flag[i]) {
    const c = Math.floor((P[3 * i + 1] - gy) / cell) * cw + Math.floor((P[3 * i] - gx) / cell);
    let a = cells.get(c); if (!a) cells.set(c, (a = [])); a.push(i);
  }
  let kept = [];
  for (const ids of cells.values()) {
    const lim = percentile(ids.map((i) => P[3 * i + 2]), 10) + g.refine_tolerance;
    for (const i of ids) if (P[3 * i + 2] <= lim) kept.push(i); else flag[i] = 0;
  }
  if (kept.length < 10) throw new Error("only a few ground points found; try a larger cloth resolution");
  const total = kept.length, stepG = Math.ceil(total / 4e6);
  if (stepG > 1) kept = kept.filter((_, i) => i % stepG === 0);
  const G = new Float64Array(kept.length * 3);
  kept.forEach((i, j) => { G[3 * j] = P[3 * i]; G[3 * j + 1] = P[3 * i + 1]; G[3 * j + 2] = P[3 * i + 2]; });
  const kd = new KD(G, 2), k = Math.min(g.idw_k, kept.length), oi = new Int32Array(k), od = new Float64Array(k);
  const idw = (x, y) => { // inverse-distance weighting of the k nearest ground points
    const m = kd.knn([x, y], k, oi, od);
    let w = 0, z = 0;
    for (let i = 0; i < m; i++) { const a = 1 / Math.max(od[i], 1e-12); w += a; z += a * G[3 * oi[i] + 2]; }
    return z / w;
  };
  const gs = 0.2, // the grid serves canopy heights only
    gw = Math.ceil((X1 - x0) / gs) + 2, gh = Math.ceil((Y1 - y0) / gs) + 2, grid = new Float64Array(gw * gh);
  for (let r = 0; r < gh; r++) for (let c = 0; c < gw; c++) grid[r * gw + c] = idw(x0 + c * gs, y0 + r * gs);
  const at = (x, y) => {
    const u = (x - x0) / gs, v = (y - y0) / gs, c = clamp(u | 0, 0, gw - 2), r = clamp(v | 0, 0, gh - 2), a = u - c, b = v - r, o = r * gw + c;
    return (grid[o] * (1 - a) + grid[o + 1] * a) * (1 - b) + (grid[o + gw] * (1 - a) + grid[o + gw + 1] * a) * b;
  };
  return { flag, at, idw, G, kd, count: total };
}
// level used for a stem minus the L1 plane of the ground within 3 m
function groundOffset(gm, x, y, gz) {
  let id = gm.kd.ball([x, y], 3);
  if (id.length < 20) return NaN;
  if (id.length > 4000) { const s = id.length / 4000; id = Array.from({ length: 4000 }, (_, i) => id[Math.floor(i * s)]); }
  return gz - planeAt(gm.G, id, x, y);
}

// ground level at a trunk from the ring 0.3-1 m outside it (inventory.ring_ground_level)
function ringGround(gm, x, y, radius) {
  for (const width of [1, 1.5]) {
    let id = gm.kd.ball([x, y], radius + width).sort((a, b) => a - b).filter((i) => Math.hypot(gm.G[3 * i] - x, gm.G[3 * i + 1] - y) > radius + 0.3);
    const sides = new Set(id.map((i) => (Math.floor(Math.atan2(gm.G[3 * i + 1] - y, gm.G[3 * i] - x) / (Math.PI / 4)) + 8) % 8));
    if (id.length < 30 || sides.size < 5) continue;
    if (id.length > 4000) { const m = id.length; id = Array.from({ length: 4000 }, (_, i) => id[Math.floor(i * (m - 1) / 3999)]); }
    return planeAt(gm.G, id, x, y);
  }
  return NaN;
}
function planeAt(G, id, x, y) { // L1 plane through the points, evaluated at x, y
  const w = new Float64Array(id.length).fill(1);
  let c = null;
  for (let it = 0; it < 5; it++) {
    const A = [[0, 0, 0], [0, 0, 0], [0, 0, 0]], b = [0, 0, 0];
    id.forEach((i, j) => { const v = [G[3 * i] - x, G[3 * i + 1] - y, 1], ww = w[j] * w[j]; for (let r = 0; r < 3; r++) { b[r] += ww * v[r] * G[3 * i + 2]; for (let s = 0; s < 3; s++) A[r][s] += ww * v[r] * v[s]; } });
    c = solve(A, b);
    if (!c) return NaN;
    id.forEach((i, j) => { w[j] = 1 / Math.sqrt(Math.max(Math.abs(G[3 * i + 2] - c[0] * (G[3 * i] - x) - c[1] * (G[3 * i + 1] - y) - c[2]), 0.02)); });
  }
  return c[2];
}

// ------------------------------------------------------------------ Quickshift++ (cpp/quickshift)
const vkey = (i, j, k) => (i * 2097152 + j) * 1024 + k;
function voxelDown(S, n, v) {
  let x0 = Infinity, y0 = Infinity, z0 = Infinity;
  for (let i = 0; i < n; i++) { x0 = Math.min(x0, S[3 * i]); y0 = Math.min(y0, S[3 * i + 1]); z0 = Math.min(z0, S[3 * i + 2]); }
  const bx = Math.floor(x0 / v) - 3, by = Math.floor(y0 / v) - 3, bz = Math.floor(z0 / v) - 3;
  const map = new Map(), of = new Int32Array(n), sum = [], cnt = [], ijk = [];
  for (let i = 0; i < n; i++) {
    const a = Math.floor(S[3 * i] / v) - bx, b = Math.floor(S[3 * i + 1] / v) - by, c = Math.floor(S[3 * i + 2] / v) - bz, key = vkey(a, b, c);
    let id = map.get(key);
    if (id === undefined) { id = cnt.length; map.set(key, id); cnt.push(0); sum.push(0, 0, 0); ijk.push(a, b, c); }
    of[i] = id; cnt[id]++;
    sum[3 * id] += S[3 * i]; sum[3 * id + 1] += S[3 * i + 1]; sum[3 * id + 2] += S[3 * i + 2];
  }
  const C = new Float64Array(sum.length);
  for (let i = 0; i < cnt.length; i++) for (let d = 0; d < 3; d++) C[3 * i + d] = sum[3 * i + d] / cnt[i];
  return { C, of, map, ijk, n: cnt.length };
}
function knnAll(pts, n, dim, k) {
  const kd = new KD(pts, dim, 3, n), nb = new Int32Array(n * k), rad = new Float64Array(n), oi = new Int32Array(k), od = new Float64Array(k), q = [0, 0, 0];
  for (let i = 0; i < n; i++) {
    for (let d = 0; d < 3; d++) q[d] = pts[3 * i + d];
    kd.knn(q, k, oi, od);
    nb.set(oi, i * k); rad[i] = Math.sqrt(od[k - 1]);
  }
  return { nb, rad };
}
function computeCores(nb, rad, n, k, dim, beta) {
  const order = Int32Array.from({ length: n }, (_, i) => i).sort((a, b) => rad[a] - rad[b] || a - b);
  const sorted = nb.slice();
  for (let i = 0; i < n; i++) sorted.subarray(i * k, i * k + k).sort();
  const mutual = (i, j) => { // is j among i's neighbours?
    let lo = i * k, hi = lo + k - 1;
    while (lo <= hi) { const m = (lo + hi) >> 1; if (sorted[m] === j) return true; if (sorted[m] < j) lo = m + 1; else hi = m - 1; }
    return false;
  };
  const par = new Int32Array(n).fill(-1), members = new Array(n), seen = new Uint8Array(n), res = new Int32Array(n).fill(-1);
  const root = (i) => { while (par[i] !== i) { par[i] = par[par[i]]; i = par[i]; } return i; };
  const f = Math.pow(1 - beta, 1 / dim);
  let pruned = 0, cons = 0, clusters = 0;
  for (let i = 0; i < n; i++) {
    const ri = rad[order[i]];
    while (pruned < n && ri > rad[order[pruned]]) {
      const a = order[pruned];
      par[a] = a; members[a] = [a];
      for (let m = a * k; m < a * k + k; m++) {
        const b = nb[m];
        if (b === a || par[b] < 0 || !mutual(b, a)) continue;
        let u = root(a), v = root(b);
        if (u === v) continue;
        if (members[u].length < members[v].length) [u, v] = [v, u];
        par[v] = u;
        for (const x of members[v]) members[u].push(x);
        members[v] = null;
        if (seen[v]) seen[u] = 1;
      }
      pruned++;
    }
    while (ri * f > rad[order[cons]]) {
      const r = root(order[cons]);
      if (!seen[r]) {
        seen[r] = 1;
        for (const x of members[r]) if (rad[x] <= ri) res[x] = clusters;
        clusters++;
      }
      cons++;
    }
  }
  return res;
}
function clusterRemaining(pts, nb, rad, n, k, cores) {
  const par = Int32Array.from({ length: n }, (_, i) => i);
  const root = (i) => { while (par[i] !== i) { par[i] = par[par[i]]; i = par[i]; } return i; };
  const first = new Map();
  for (let i = 0; i < n; i++) if (cores[i] >= 0) { const f = first.get(cores[i]); if (f === undefined) first.set(cores[i], i); else par[root(i)] = root(f); }
  for (let i = 0; i < n; i++) {
    if (cores[i] >= 0) continue;
    let next = -1;
    for (let j = i * k; j < i * k + k; j++) if (rad[nb[j]] < rad[i]) { next = nb[j]; break; }
    if (next < 0) { // a local density peak: the nearest denser point anywhere
      let best = Infinity;
      for (let j = 0; j < n; j++) if (rad[j] < rad[i]) {
        const d = (pts[3 * j] - pts[3 * i]) ** 2 + (pts[3 * j + 1] - pts[3 * i + 1]) ** 2 + (pts[3 * j + 2] - pts[3 * i + 2]) ** 2;
        if (d < best) { best = d; next = j; }
      }
    }
    if (next >= 0) { const a = root(i), b = root(next); if (a !== b) par[a] = b; }
  }
  const lab = new Map(), out = new Int32Array(n);
  for (let i = 0; i < n; i++) { const r = root(i); let l = lab.get(r); if (l === undefined) lab.set(r, (l = lab.size)); out[i] = l; }
  return out;
}
function quickshift(pts, n, sp) {
  const k = sp.k, all = knnAll(pts, n, 3, k), LO = 1.0, HI = 2.2, low = [];
  for (let i = 0; i < n; i++) if (pts[3 * i + 2] >= LO && pts[3 * i + 2] <= HI) low.push(i);
  if (!(sp.lower_trunk_cores && low.length >= k + 1)) {
    const two = knnAll(pts, n, 2, k);
    return clusterRemaining(pts, all.nb, all.rad, n, k, computeCores(two.nb, two.rad, n, k, 2, sp.beta));
  }
  const kc = Math.max(10, Math.min(k, Math.round(k * Math.sqrt(low.length / n)))), Q = new Float64Array(low.length * 3);
  low.forEach((i, j) => { for (let d = 0; d < 3; d++) Q[3 * j + d] = pts[3 * i + d]; });
  const two = knnAll(Q, low.length, 2, kc), cl = computeCores(two.nb, two.rad, low.length, kc, 2, sp.beta), cores = new Int32Array(n).fill(-1);
  low.forEach((i, j) => (cores[i] = cl[j]));
  const lab = clusterRemaining(pts, all.nb, all.rad, n, k, cores), kd = new KD(Q, 2), oi = [0], od = [0], out = lab.slice();
  for (let i = 0; i < n; i++) if (pts[3 * i + 2] > HI && kd.knn([pts[3 * i], pts[3 * i + 1]], 1, oi, od, 1)) out[i] = lab[low[oi[0]]];
  return out;
}
function segmentTrees(S, n, sp) {
  if (n < sp.k + 1) throw new Error(`only ${n} points between ${sp.min_z} and ${sp.max_z} m (need > k=${sp.k})`);
  const v = voxelDown(S, n, sp.voxel_size);
  if (v.n < sp.k + 1) throw new Error(`${v.n} points after voxel downsampling (need > k=${sp.k})`);
  const low = quickshift(v.C, v.n, sp), lab = new Int32Array(n), cache = new Map();
  const near = (id, r) => { // voxels around voxel id
    const key = id * 4 + r;
    let a = cache.get(key);
    if (!a) {
      a = [];
      const [i, j, k] = v.ijk.slice(3 * id, 3 * id + 3);
      for (let x = -r; x <= r; x++) for (let y = -r; y <= r; y++) for (let z = -r; z <= r; z++) { const m = v.map.get(vkey(i + x, j + y, k + z)); if (m !== undefined) a.push(m); }
      cache.set(key, a);
    }
    return a;
  };
  for (let i = 0; i < n; i++) { // every point takes the label of the nearest voxel centre
    const x = S[3 * i], y = S[3 * i + 1], z = S[3 * i + 2], own = v.of[i], C = v.C;
    let best = (C[3 * own] - x) ** 2 + (C[3 * own + 1] - y) ** 2 + (C[3 * own + 2] - z) ** 2, id = own;
    if (best > 1e-12) for (const m of near(own, best <= sp.voxel_size ** 2 ? 1 : 2)) {
      const d = (C[3 * m] - x) ** 2 + (C[3 * m + 1] - y) ** 2 + (C[3 * m + 2] - z) ** 2;
      if (d < best) { best = d; id = m; }
    }
    lab[i] = low[id];
  }
  return { lab, voxels: v.n };
}

// ------------------------------------------------------------------ several stems in one cluster
const take = (P, ids) => { const o = new Float64Array(ids.length * 3); ids.forEach((i, j) => { o[3 * j] = P[3 * i]; o[3 * j + 1] = P[3 * i + 1]; o[3 * j + 2] = P[3 * i + 2]; }); return o; };
const median = (a) => percentile(a, 50);
function splitMultiStem(trees, f) {
  const out = new Map(), parent = new Map();
  let next = Math.max(-1, ...trees.keys()) + 1;
  for (const [tid, P] of [...trees].sort((a, b) => a[0] - b[0])) {
    const n = P.length / 3, band = [], other = [];
    for (let i = 0; i < n; i++) (Math.abs(P[3 * i + 2] - f.breast_height) <= f.band_half_width ? band : other).push(i);
    if (band.length < 2 * f.min_band_points) { out.set(tid, P); continue; }
    const c = Math.min(0.02, f.stem_gap / 4), cells = new Map(), rep = [], cnt = [], mem = [];
    for (const i of band) {
      const key = Math.floor(P[3 * i] / c) * 4194304 + Math.floor(P[3 * i + 1] / c);
      let id = cells.get(key);
      if (id === undefined) { id = cnt.length; cells.set(key, id); rep.push(P[3 * i], P[3 * i + 1], 0); cnt.push(0); mem.push([]); }
      cnt[id]++; mem[id].push(i);
    }
    // DBSCAN with min_samples = 2 is single linkage at stem_gap; lone cells are noise
    const m = cnt.length, kd = new KD(Float64Array.from(rep), 2), lab = new Int32Array(m).fill(-1);
    let nl = 0;
    for (let s = 0; s < m; s++) {
      if (lab[s] >= 0) continue;
      const st = [s]; lab[s] = nl;
      while (st.length) { const a = st.pop(); for (const b of kd.ball([rep[3 * a], rep[3 * a + 1]], f.stem_gap)) if (lab[b] < 0) { lab[b] = nl; st.push(b); } }
      nl++;
    }
    let comps = Array.from({ length: nl }, () => ({ ids: [], cells: 0 }));
    for (let i = 0; i < m; i++) { comps[lab[i]].cells++; for (const j of mem[i]) comps[lab[i]].ids.push(j); }
    comps = comps.filter((q) => q.cells > 1 && q.ids.length >= f.min_band_points);
    for (const q of comps) { q.x = median(q.ids.map((i) => P[3 * i])); q.y = median(q.ids.map((i) => P[3 * i + 1])); }
    if (other.length >= 10 && comps.length > 1) {
      const r = Math.max(0.35, 2 * f.stem_gap);
      comps = comps.filter((q) => { let s = 0; for (const i of other) if (Math.hypot(P[3 * i] - q.x, P[3 * i + 1] - q.y) <= r && ++s >= 5) return true; return false; });
    }
    if (comps.length <= 1) { out.set(tid, P); continue; }
    comps.sort((a, b) => b.ids.length - a.ids.length);
    const own = comps.map(() => []);
    for (let i = 0; i < n; i++) {
      let b = 0, bd = Infinity;
      comps.forEach((q, j) => { const d = (P[3 * i] - q.x) ** 2 + (P[3 * i + 1] - q.y) ** 2; if (d < bd) { bd = d; b = j; } });
      own[b].push(i);
    }
    own.forEach((ids, j) => { const id = j ? next++ : tid; out.set(id, take(P, ids)); parent.set(id, tid); });
  }
  return { trees: out, parent };
}

// ------------------------------------------------------------------ stem fit (robust_fit.py)
// theta = [x0, y0, a, b, r] or [..., taper]; r is the radius at breast height
function residuals(t, P, zr) {
  const n = P.length / 3, e = new Float64Array(n), w = Math.hypot(t[2], t[3], 1), dx = t[2] / w, dy = t[3] / w, dz = 1 / w, s = t.length > 5 ? t[5] : 0;
  for (let i = 0; i < n; i++) {
    const x = P[3 * i] - t[0], y = P[3 * i + 1] - t[1], z = P[3 * i + 2] - zr, al = x * dx + y * dy + z * dz;
    e[i] = Math.hypot(x - al * dx, y - al * dy, z - al * dz) - (t[4] + s * z);
  }
  return e;
}
function jacRow(t, P, i, zr, J) {
  const w = Math.hypot(t[2], t[3], 1), dx = t[2] / w, dy = t[3] / w, dz = 1 / w, x = P[3 * i] - t[0], y = P[3 * i + 1] - t[1], z = P[3 * i + 2] - zr;
  const al = x * dx + y * dy + z * dz, px = x - al * dx, py = y - al * dy, r = Math.max(Math.hypot(px, py, z - al * dz), 1e-12);
  J[0] = -px / r; J[1] = -py / r; J[2] = -al * px / r / w; J[3] = -al * py / r / w; J[4] = -1;
  if (t.length > 5) J[5] = -z;
}
const gmW = (e, c2) => { const q = c2 / (c2 + e * e); return q * q; };
const gmCost = (e, c) => { const c2 = c * c; let s = 0; for (const v of e) s += c2 * v * v / (c2 + v * v); return 0.5 * s; };
function ransacCircle(P, it, tol, rmin, rmax, rnd) {
  const n = P.length / 3;
  if (n < 3) throw new FitError(`need >= 3 points for RANSAC, got ${n}`);
  // big bands are scored on 3,000 random points (the refinement below uses all of them)
  const m = Math.min(n, 3000), X = new Float64Array(m), Y = new Float64Array(m);
  const mx = P[0], my = P[1];
  for (let i = 0; i < m; i++) { const j = n > m ? (rnd() * n) | 0 : i; X[i] = P[3 * j] - mx; Y[i] = P[3 * j + 1] - my; }
  let best = null, bc = -1;
  for (let t = 0; t < it; t++) {
    const i = (rnd() * m) | 0, j = (rnd() * m) | 0, k = (rnd() * m) | 0;
    const ax = X[i], ay = Y[i], bx = X[j], by = Y[j], cx = X[k], cy = Y[k], den = 2 * (ax * (by - cy) + bx * (cy - ay) + cx * (ay - by));
    if (Math.abs(den) <= 1e-12) continue;
    const a2 = ax * ax + ay * ay, b2 = bx * bx + by * by, c2 = cx * cx + cy * cy;
    const ux = (a2 * (by - cy) + b2 * (cy - ay) + c2 * (ay - by)) / den, uy = (a2 * (cx - bx) + b2 * (ax - cx) + c2 * (bx - ax)) / den, r = Math.hypot(ax - ux, ay - uy);
    if (!(r >= rmin && r <= rmax)) continue;
    const lo = Math.max(0, r - tol) ** 2, hi = (r + tol) ** 2;
    let c = 0;
    for (let q = 0; q < m; q++) { const dx = X[q] - ux, dy = Y[q] - uy, d = dx * dx + dy * dy; if (d > lo && d < hi) c++; }
    if (c > bc) { bc = c; best = [ux + mx, uy + my, r]; }
  }
  if (!best) throw new FitError(`RANSAC found no circle with radius in [${rmin}, ${rmax}] m`);
  return best;
}
function refineCylinder(P, t0, zr, scale, iters) {
  let t = [...t0], e = residuals(t, P, zr), cost = gmCost(e, scale), lam = 1e-3;
  const p = t.length, n = P.length / 3, J = new Float64Array(p), c2 = scale * scale;
  for (let it = 0; it < iters; it++) {
    const H = Array.from({ length: p }, () => new Float64Array(p)), g = new Float64Array(p);
    for (let i = 0; i < n; i++) {
      jacRow(t, P, i, zr, J);
      const w = gmW(e[i], c2);
      for (let a = 0; a < p; a++) { const v = w * J[a]; g[a] += v * e[i]; for (let b = a; b < p; b++) H[a][b] += v * J[b]; }
    }
    for (let a = 0; a < p; a++) for (let b = 0; b < a; b++) H[a][b] = H[b][a];
    let ok = false;
    for (let s = 0; s < 10; s++) {
      const A = H.map((r, a) => { const q = Array.from(r); q[a] += lam * Math.max(r[a], 1e-9); return q; });
      const d = solve(A, Array.from(g, (v) => -v));
      if (!d) { lam *= 10; continue; }
      const c = t.map((v, a) => v + d[a]), ec = residuals(c, P, zr), cc = gmCost(ec, scale);
      if (Number.isFinite(cc) && cc <= cost) {
        t = c; e = ec; lam = Math.max(lam / 3, 1e-9); ok = true;
        if (cost - cc < 1e-9 * Math.max(cost, 1e-12) || Math.hypot(...d) < 1e-5) return [t, true];
        cost = cc;
        break;
      }
      lam *= 10;
    }
    if (!ok) return [t, true];
  }
  return [t, false];
}
function anglesOf(t, P, zr, keep) {
  const w = Math.hypot(t[2], t[3], 1), d = [t[2] / w, t[3] / w, 1 / w], ref = Math.abs(d[0]) < 0.9 ? [1, 0, 0] : [0, 1, 0];
  const X = (a, b) => [a[1] * b[2] - a[2] * b[1], a[2] * b[0] - a[0] * b[2], a[0] * b[1] - a[1] * b[0]];
  let u = X(d, ref); const l = Math.hypot(...u); u = u.map((v) => v / l);
  const v = X(d, u), out = [];
  for (let i = 0; i < P.length / 3; i++) {
    if (keep && !keep[i]) continue;
    const x = P[3 * i] - t[0], y = P[3 * i + 1] - t[1], z = P[3 * i + 2] - zr;
    out.push(Math.atan2(x * v[0] + y * v[1] + z * v[2], x * u[0] + y * u[1] + z * u[2]));
  }
  return Float64Array.from(out);
}
function arcCoverage(ang) {
  const n = ang.length;
  if (!n) return [0, 360];
  const a = ang.map((v) => v * 180 / Math.PI).sort(), tol = clamp(360 * (Math.log(Math.max(n, 2)) + 1) / n, 10, 60);
  let un = 0, mx = 0;
  for (let i = 0; i < n; i++) { const g = i + 1 < n ? a[i + 1] - a[i] : a[0] + 360 - a[i]; if (g > tol) un += g; if (g > mx) mx = g; }
  return [clamp(1 - un / 360, 0, 1), mx];
}
const bandOf = (P, f, hw = f.band_half_width) => { const id = []; for (let i = 0; i < P.length / 3; i++) if (Math.abs(P[3 * i + 2] - f.breast_height) <= hw) id.push(i); return take(P, id); };

function trunkFeatures(t, P, f) {
  const r = t[4], e = residuals(t, P, f.breast_height), lim = Math.max(0.05, 0.3 * r), n = e.length;
  const cap = Math.max(f.stem_check_top, f.breast_height + 0.5), minTop = f.breast_height + 0.3;
  let top = cap;
  for (let lo = 1.0; lo < cap - 1e-9; lo += 0.1) {
    if (lo + 0.1 <= minTop + 1e-9) continue;
    let m = 0, s = 0;
    for (let i = 0; i < n; i++) { const z = P[3 * i + 2]; if (z >= lo && z < lo + 0.1) { m++; if (Math.abs(e[i]) < lim) s++; } }
    if (m >= 20 && s / m < f.crown_slice_dominance) { top = lo; break; }
  }
  let zone = 0, near = 0, band = 0, inside = 0;
  const bins = new Array(Math.max(1, Math.floor((top + 1e-9 - 1) / 0.1 + 1e-6))).fill(0);
  for (let i = 0; i < n; i++) {
    const z = P[3 * i + 2];
    if (z >= 1 && z <= top) { zone++; if (Math.abs(e[i]) < lim) { near++; const b = Math.floor((z - 1) / 0.1); if (b < bins.length) bins[b]++; else if (b === bins.length && z <= 1 + bins.length * 0.1) bins[b - 1]++; } }
    if (Math.abs(z - f.breast_height) <= f.band_half_width) { band++; if (e[i] < -0.4 * r) inside++; }
  }
  if (!zone) return { dominance: 0, continuity: 0, interior: 1, top };
  let need = Math.max(5, Math.floor(0.01 * near));
  const pos = bins.filter((c) => c > 0);
  if (pos.length) need = Math.max(3, Math.min(need, Math.floor(0.3 * median(pos))));
  let cont = bins.filter((c) => c >= need).length / bins.length;
  if (bins[bins.length - 1] < need) cont = Math.min(cont, Math.max(0, f.min_stem_continuity - 0.01));
  return { dominance: near / zone, continuity: cont, interior: band ? inside / band : 1, top };
}
function rootFlare(P, f, rnd) {
  const cut = (a, b) => { const id = []; for (let i = 0; i < P.length / 3; i++) if (P[3 * i + 2] >= a && P[3 * i + 2] <= b) id.push(i); return take(P, id); };
  const lo = cut(0.65, 0.95), hi = cut(1.65, 1.95);
  if (lo.length < 45 || hi.length < 45) return null;
  try {
    const a = ransacCircle(lo, 200, f.inlier_tolerance, f.min_radius, f.max_radius, rnd), b = ransacCircle(hi, 200, f.inlier_tolerance, f.min_radius, f.max_radius, rnd);
    return a[2] > 1.25 * b[2] ? 2 * b[2] : null;
  } catch { return null; }
}
function verticalFit(band, f, rnd) {
  if (f.min_fit_arc_coverage <= 0) return null;
  let c;
  try { c = ransacCircle(band, f.ransac_iterations, f.inlier_tolerance, f.min_radius, f.max_radius, rnd); } catch { return null; }
  const t = [c[0], c[1], 0, 0, c[2]], on = residuals(t, band, f.breast_height).map((v) => (Math.abs(v) < f.inlier_tolerance ? 1 : 0)), s = on.reduce((a, b) => a + b, 0);
  if (s < 10 || s / on.length < f.min_one_sided_inlier_ratio) return null;
  return arcCoverage(anglesOf(t, band, f.breast_height, on))[0] < f.min_fit_arc_coverage ? t : null;
}
function mainStrip(P, t, gap = 0.1) {
  const n = P.length / 3;
  if (n < 2) return P;
  const a = Array.from({ length: n }, (_, i) => Math.atan2(P[3 * i + 1] - t[1], P[3 * i] - t[0])), o = a.map((_, i) => i).sort((i, j) => a[i] - a[j]);
  let s = 0, mx = -1;
  for (let i = 0; i < n; i++) { const g = (i + 1 < n ? a[o[i + 1]] : a[o[0]] + 2 * Math.PI) - a[o[i]]; if (g > mx) { mx = g; s = (i + 1) % n; } }
  const rot = [...o.slice(s), ...o.slice(0, s)], pieces = [[rot[0]]];
  for (let i = 1; i < n; i++) { let g = a[rot[i]] - a[rot[i - 1]]; if (g < 0) g += 2 * Math.PI; if (g * t[4] > gap) pieces.push([]); pieces[pieces.length - 1].push(rot[i]); }
  return take(P, pieces.reduce((x, y) => (y.length > x.length ? y : x)));
}
function visibleWidthFit(strip, t, f, why, info) {
  const A = mainStrip(strip, t), n = A.length / 3;
  if (n < 10) throw new FitError(`not trunk-like: ${why}, and too few points on it to measure its width`);
  let mx = 0, my = 0, xx = 0, yy = 0, xy = 0;
  for (let i = 0; i < n; i++) { mx += A[3 * i] / n; my += A[3 * i + 1] / n; }
  for (let i = 0; i < n; i++) { const x = A[3 * i] - mx, y = A[3 * i + 1] - my; xx += x * x; yy += y * y; xy += x * y; }
  const th = 0.5 * Math.atan2(2 * xy, xx - yy), c = Math.cos(th), s = Math.sin(th), al = [], ac = [];
  for (let i = 0; i < n; i++) { const x = A[3 * i] - mx, y = A[3 * i + 1] - my; al.push(x * c + y * s); ac.push(-x * s + y * c); }
  let width = percentile(al, 98) - percentile(al, 2);
  const depth = percentile(ac, 95) - percentile(ac, 5);
  if (depth < 0.134 * width - 0.03) throw new FitError(`not trunk-like: ${why}, and the visible strip is flat (${Math.round(width * 100)} cm wide, ${Math.round(depth * 100)} cm deep): a wall, fence or structure?`);
  width = clamp(width, 2 * f.min_radius, 2 * f.max_radius);
  const ux = mx - t[0], uy = my - t[1], l = Math.hypot(ux, uy) || 1, k = (t[4] - width / 2) / l;
  const hi = Math.min(Math.max(2 * t[4], 2 * width), 2 * f.max_radius), lo = 0.9 * width;
  if (f.min_dbh > 0 && hi < f.min_dbh) throw new FitError(`DBH at most ${(hi * 100).toFixed(1)} cm is below the minimum`);
  return { ...info, x: t[0] + ux * k, y: t[1] + uy * k, a: t[2], b: t[3], radius: width / 2, dbh: width, lo, hi, method: "visible width (lower bound)", notes: [],
    warnings: [`diameter not determinable (${why}): DBH ${(width * 100).toFixed(1)} cm is the visible stem width, a lower bound; the true DBH lies between about ${Math.round(lo * 100)} and ${Math.round(hi * 100)} cm`] };
}

// a sparsely scanned object that is plainly a trunk (is_clear_trunk in robust_fit.py)
function clearTrunk(t, P, cov, density, f) {
  const r = t[4], tol = f.inlier_tolerance;
  if (!f.sparse_trunk_min_dbh || 2 * r < f.sparse_trunk_min_dbh || cov < f.one_sided_arc || density < 80) return false;
  const e = residuals(t, P, f.breast_height), slices = new Array(15).fill(0);
  let on = 0, inside = 0, outside = 0;
  for (let i = 0; i < e.length; i++) {
    const z = P[3 * i + 2], surface = Math.abs(e[i]) < tol;
    if (surface && z >= 1 && z <= 2.5) slices[Math.min(14, Math.floor((z - 1) * 10 + 1e-9))]++;
    if (Math.abs(z - f.breast_height) > f.band_half_width) continue;
    if (surface) on++;
    if (e[i] < -0.4 * r) inside++;
    if (e[i] > 0.03 && e[i] < 0.07) outside++;
  }
  const surface = on / (4 * r * tol);
  if (inside / (0.6 * r) ** 2 > 0.25 * surface || outside / ((r + 0.07) ** 2 - (r + 0.03) ** 2) > 0.5 * surface) return false;
  return slices.filter((c) => c >= 5).length / 15 >= f.min_stem_continuity;
}

function fitWindow(P, f, seed, taper = false, full = false) {
  const zr = f.breast_height, band = full ? P : bandOf(P, f), nb = band.length / 3;
  if (nb < f.min_band_points) throw new FitError(`only ${nb} points in the ${full ? "segmented stem-height slice" : `breast-height band [${(zr - f.band_half_width).toFixed(2)}, ${(zr + f.band_half_width).toFixed(2)}] m`} (need ${f.min_band_points})`);
  const rnd = rngOf(f.seed, seed), c0 = ransacCircle(band, f.ransac_iterations, f.inlier_tolerance, f.min_radius, f.max_radius, rnd);
  let [t, conv] = refineCylinder(band, [c0[0], c0[1], 0, 0, c0[2], ...(taper ? [0] : [])], zr, f.kernel_scale, f.lsq_iterations);
  if (!t.every(Number.isFinite)) throw new FitError("refinement diverged (non-finite parameters)");
  if (taper && Math.abs(t[5]) > 0.05) throw new FitError(`implausible taper ${(t[5] * 200).toFixed(1)} cm/m of diameter`);
  if (taper && full) for (let i = 0; i < nb; i++) { const q = t[4] + t[5] * (band[3 * i + 2] - zr); if (q <= f.min_radius || q > f.max_radius) throw new FitError("tapered stem radius leaves the configured limits within the height slice"); }
  let tilt = Math.atan(Math.hypot(t[2], t[3])) * 180 / Math.PI, vertical = false;
  const badT = () => !vertical && tilt > f.max_tilt_deg, badR = () => !(t[4] >= f.min_radius && t[4] <= f.max_radius);
  if ((badT() || badR()) && !taper) { const v = verticalFit(band, f, rngOf(f.seed, seed, 1)); if (v) { t = v; conv = true; tilt = 0; vertical = true; } }
  if (badT()) throw new FitError(`fitted axis tilt ${tilt.toFixed(1)} deg exceeds max ${f.max_tilt_deg} deg`);
  if (badR()) throw new FitError(`fitted radius ${t[4].toFixed(3)} m outside [${f.min_radius}, ${f.max_radius}] m`);
  const r = t[4], e = residuals(t, band, zr), inl = new Uint8Array(nb);
  let ni = 0, ss = 0;
  for (let i = 0; i < nb; i++) if (Math.abs(e[i]) < f.inlier_tolerance) { inl[i] = 1; ni++; ss += e[i] * e[i]; }
  const ratio = ni / nb, [cov, gap] = arcCoverage(anglesOf(t, band, zr, inl)), short = f.reject_non_stems && cov < f.min_fit_arc_coverage, tf = trunkFeatures(t, P, f);
  if (f.reject_non_stems) {
    const pr = [];
    if (tf.dominance < f.min_stem_dominance) pr.push(`only ${pct(tf.dominance)} of points between 1 m and the crown lie on the trunk surface`);
    if (tf.continuity < f.min_stem_continuity) pr.push(`trunk surface continuous over only ${pct(tf.continuity)} of the height between 1 m and the crown`);
    if (tf.interior > f.max_interior_fraction && !short) pr.push(`${pct(tf.interior)} of breast-height points fill the inside (foliage or shrub?)`);
    const z = new Float64Array(P.length / 3); for (let i = 0; i < z.length; i++) z[i] = P[3 * i + 2];
    const top = percentile(z, 95);
    if (top < zr + f.min_top_above_breast_height) pr.push(`only reaches ${top.toFixed(1)} m (needs ${(zr + f.min_top_above_breast_height).toFixed(1)} m; low shrub or stump?)`);
    if (pr.length) throw new FitError("not trunk-like: " + pr.join("; "));
  }
  if (f.min_dbh > 0 && 2 * r < f.min_dbh && !short) throw new FitError(`DBH ${(200 * r).toFixed(1)} cm is below the minimum of ${(f.min_dbh * 100).toFixed(1)} cm`);
  const density = ni / (Math.max(cov, 0.05) * Math.PI * 2 * r * 2 * f.band_half_width);
  let need = f.min_surface_density;
  if (f.adaptive_surface_density && nb >= 3 && need > 0) {
    const kd = new KD(band, 3), oi = [0, 0], od = [0, 0], sp = [];
    for (let i = 0; i < nb; i++) { kd.knn([band[3 * i], band[3 * i + 1], band[3 * i + 2]], 2, oi, od); if (od[1] > 1e-12) sp.push(Math.sqrt(od[1])); }
    if (sp.length) need = Math.max(0.25 * need, Math.min(need, 1 / median(sp) ** 2));
  }
  const info = { theta: t, nBand: nb, inlierRatio: ratio, rmse: ni ? Math.sqrt(ss / ni) : NaN, coverage: cov, gap, tilt, converged: conv, density, hw: f.band_half_width, ...tf };
  let sparse = false;
  if (f.reject_non_stems) {
    const pr = [];
    if (density < need) sparse = !full && clearTrunk(t, P, cov, density, f);
    if (density < need && !sparse) pr.push(`only ${Math.round(density)} points per m^2 on the seen trunk surface (need ${Math.round(need)}; sparse scatter?)`);
    if (ratio < f.min_trunk_inlier_ratio) pr.push(`only ${pct(ratio)} of breast-height points on the fitted surface`);
    if (cov < f.one_sided_arc && ratio < f.min_one_sided_inlier_ratio) pr.push(`seen from one side (${pct(cov)}) with only ${pct(ratio)} of breast-height points on the circle (foliage, a structure or several stems?)`);
    if (pr.length) throw new FitError("not trunk-like: " + pr.join("; "));
    if (cov < f.min_fit_arc_coverage) {
      const id = []; for (let i = 0; i < nb; i++) if (Math.abs(e[i]) < Math.max(2.5 * f.inlier_tolerance, 0.05)) id.push(i);
      return visibleWidthFit(take(band, id), t, f, `seen over only ${pct(cov)} of the circumference` + (vertical ? "; lean not measurable, axis assumed vertical" : ""), info);
    }
  }
  // confidence interval: cluster-robust covariance over angular sectors, plus systematic terms
  const dbh = 2 * r, q = 1 - (1 - f.confidence) / 2, zq = zQuantile(q), view = f.ovality_sd * dbh * 3 * (1 - clamp(cov, 0, 1)), sys = Math.hypot(f.model_sd, view);
  const p = t.length, A = Array.from({ length: p }, () => new Array(p).fill(0)), S = new Map(), J = new Float64Array(p), c2 = f.kernel_scale ** 2, ang = anglesOf(t, band, zr);
  for (let i = 0; i < nb; i++) {
    jacRow(t, band, i, zr, J);
    const w = gmW(e[i], c2), s = Math.floor((ang[i] + Math.PI) / (2 * Math.PI) * f.n_sectors) % f.n_sectors;
    let v = S.get(s); if (!v) S.set(s, (v = new Float64Array(p)));
    for (let a = 0; a < p; a++) { v[a] += J[a] * w * e[i]; for (let b = 0; b < p; b++) A[a][b] += w * J[a] * J[b]; }
  }
  const G = S.size;
  if (G < 3) throw new FitError(`only ${G} angular sectors contain points; CI is not identifiable`);
  const row = solve(A, Array.from({ length: p }, (_, i) => (i === 4 ? 1 : 0)));
  if (!row) throw new FitError("covariance is not finite; geometry is degenerate");
  let vr = 0; for (const v of S.values()) { let d = 0; for (let a = 0; a < p; a++) d += row[a] * v[a]; vr += d * d; }
  vr *= G / (G - 1) * ((nb - 1) / Math.max(nb - p, 1));
  const half = Math.hypot(tQuantile(q, G - 1) * 2 * Math.sqrt(vr), zq * sys), warnings = [], notes = [];
  if (sparse) warnings.push(`sparse scan: only ${Math.round(density)} points per m^2 on the trunk (${Math.round(need)} expected); kept because it is wide, hollow and unbroken`);
  if (f.detect_root_flare) { const u = rootFlare(P, f, rnd); if (u) warnings.push(`root flare suspected: lower stem is wider than upper stem (${(u * 100).toFixed(1)} cm at 1.8 m)`); }
  if (cov < f.min_arc_coverage) warnings.push(`low arc coverage (${pct(cov)}): stem seen from one side; DBH assumes a round stem, interval widened by +/-${(zq * view * 100).toFixed(1)} cm`);
  else if (cov < 0.6) notes.push(`seen over ${pct(cov)} of the outline: DBH assumes a round stem, interval widened by +/-${(zq * view * 100).toFixed(1)} cm for possible non-roundness`);
  if (2 * half / dbh > f.max_relative_ci_width) warnings.push(`wide CI (${pct(2 * half / dbh)} of DBH)`);
  if (ratio < f.min_inlier_ratio) warnings.push(`low inlier ratio (${pct(ratio)}): clutter or branches in ${full ? "segmented height slice" : "band"}`);
  if (!conv) warnings.push("refinement hit the iteration limit");
  return { ...info, sparse, x: t[0], y: t[1], a: t[2], b: t[3], radius: r, dbh, lo: Math.max(dbh - half, 0), hi: dbh + half, method: "breast-height band", warnings, notes };
}
function fitStemRaw(P, f, seed) {
  if (f.full_height_taper) {
    try { const s = fitWindow(P, f, seed, true, true); s.method = "full-height taper"; s.notes.push("fit used all points in the segmented height slice"); return s; }
    catch (x) { if (!(x instanceof FitError) || !f.complete_partial_stems) throw x; }
  }
  if (!f.complete_partial_stems) return fitWindow(P, f, seed);
  let base = null, err = null, best = null;
  try { base = fitWindow(P, f, seed); } catch (x) { if (!(x instanceof FitError)) throw x; err = x; }
  if (base && base.coverage >= Math.max(f.min_arc_coverage, 0.6)) return base;
  const top = Math.min(f.max_band_half_width, f.breast_height - 0.2), n0 = bandOf(P, f).length;
  for (let hw = +(f.band_half_width + 0.1).toFixed(3); hw <= top + 1e-9; hw = +(hw + 0.1).toFixed(3)) {
    if (bandOf(P, f, hw).length <= 1.1 * n0) continue;
    let c;
    try { c = fitWindow(P, { ...f, band_half_width: hw }, seed, true); } catch (x) { if (x instanceof FitError) continue; throw x; }
    if (c.inlierRatio < f.min_inlier_ratio || c.method.startsWith("visible")) continue;
    if (!best || c.coverage > best.coverage) best = c;
    if (c.coverage >= f.complete_target_coverage) break;
  }
  if (best && (!base || best.coverage >= base.coverage + 0.1)) { best.method = "taller window (taper)"; best.notes.push(`completed to ${pct(best.coverage)} of the circumference using breast height +/-${best.hw.toFixed(2)} m`); return best; }
  if (!base) throw err;
  return base;
}
function fitStem(P, f, seed) {
  let s; // the sparse trunk rule is a last resort, so it changes no other fit
  try { s = fitStemRaw(P, { ...f, sparse_trunk_min_dbh: 0 }, seed); }
  catch (x) { if (!(x instanceof FitError) || !f.sparse_trunk_min_dbh || !x.message.includes("points per m^2 on the seen")) throw x; s = fitStemRaw(P, f, seed); }
  const o = f.dbh_offset;
  if (o) { s.dbh += o; s.lo = Math.max(s.lo + o, 0); s.hi += o; s.radius = s.dbh / 2; s.notes.push(`DBH corrected by ${(o * 100).toFixed(1)} cm`); }
  return s;
}

// ------------------------------------------------------------------ what is overhead (structures.py)
class Overhead {
  constructor(N, rawZ) { // N: x, y, height; thinned to 5 cm
    const seen = new Set(), o = [], z = [];
    for (let i = 0; i < rawZ.length; i++) {
      const h = N[3 * i + 2];
      if (h < 1.5 || h > 40) continue;
      const key = vkey(Math.floor(N[3 * i] / 0.05) + 100000, Math.floor(N[3 * i + 1] / 0.05) + 100000, Math.floor(h / 0.05));
      if (seen.has(key)) continue;
      seen.add(key); o.push(N[3 * i], N[3 * i + 1], h); z.push(rawZ[i]);
    }
    this.p = Float64Array.from(o); this.z = z; this.kd = new KD(this.p, 2);
  }
  roof(x, y, r, base, seed) {
    const p = this.p, id = this.kd.ball([x, y], 1.5).filter((i) => p[3 * i + 2] > base && p[3 * i + 2] < 8 && Math.hypot(p[3 * i] - x, p[3 * i + 1] - y) > r + 0.1), n = id.length;
    if (n < 100) return null;
    const Q = new Float64Array(3 * n), rnd = rngOf(seed, 77), off = median(id.map((i) => p[3 * i + 2] - this.z[i]));
    id.forEach((i, j) => { Q[3 * j] = p[3 * i] - x; Q[3 * j + 1] = p[3 * i + 1] - y; Q[3 * j + 2] = this.z[i]; });
    let best = null, bc = -1;
    for (let t = 0; t < 800; t++) {
      const a = 3 * ((rnd() * n) | 0), b = 3 * ((rnd() * n) | 0), c = 3 * ((rnd() * n) | 0);
      const ux = Q[b] - Q[a], uy = Q[b + 1] - Q[a + 1], uz = Q[b + 2] - Q[a + 2], vx = Q[c] - Q[a], vy = Q[c + 1] - Q[a + 1], vz = Q[c + 2] - Q[a + 2];
      let nx = uy * vz - uz * vy, ny = uz * vx - ux * vz, nz = ux * vy - uy * vx;
      const l = Math.hypot(nx, ny, nz);
      if (l < 1e-9 || Math.abs(nz / l) < 0.8) continue;
      nx /= l; ny /= l; nz /= l;
      const d = nx * Q[a] + ny * Q[a + 1] + nz * Q[a + 2];
      let s = 0;
      for (let i = 0; i < 3 * n; i += 3) if (Math.abs(nx * Q[i] + ny * Q[i + 1] + nz * Q[i + 2] - d) < 0.03) s++;
      if (s > bc) { bc = s; best = [nx, ny, nz, d]; }
    }
    if (!best) return null;
    const cells = new Set(), zs = [];
    let on = 0, near = 0;
    for (let i = 0; i < 3 * n; i += 3) {
      const d = Math.abs(best[0] * Q[i] + best[1] * Q[i + 1] + best[2] * Q[i + 2] - best[3]);
      if (d < 0.5) near++;
      if (d < 0.03) { on++; zs.push(Q[i + 2]); cells.add(Math.floor((Q[i] + x) / 0.2) * 1e6 + Math.floor((Q[i + 1] + y) / 0.2)); }
    }
    return { layer: on / Math.max(1, near), span: cells.size / (Math.PI * 1.5 ** 2 / 0.04), height: median(zs) + off };
  }
  column(x, y, radius) {
    const p = this.p, id = this.kd.ball([x, y], 3).filter((i) => p[3 * i + 2] > 2.5), r = Math.max(radius, 0.05), col = [];
    if (id.length < 20) return [NaN, NaN];
    let crown = 0;
    for (const i of id) { const d = Math.hypot(p[3 * i] - x, p[3 * i + 1] - y); if (d < r + 0.3) col.push(p[3 * i + 2]); else if (d >= r + 0.5) crown++; }
    return [col.length >= 20 ? percentile(col, 99) : NaN, crown / Math.max(1, crown + col.length)];
  }
}
Overhead.prototype.post = function (x, y, radius) { // OverheadIndex.bare_post
  const p = this.p, r = Math.max(radius, 0.05), core = [], shell = [], ring = [], far = [];
  for (const i of this.kd.ball([x, y], 4)) {
    const d = Math.hypot(p[3 * i] - x, p[3 * i + 1] - y), z = p[3 * i + 2];
    if (d < r + 0.15) { if (z > 1.5) core.push(z); } else if (d < r + 0.7) { shell.push(z); ring.push([z, Math.floor(Math.atan2(p[3 * i + 1] - y, p[3 * i] - x) / (Math.PI / 4)) & 7]); }
    if (d >= 1) far.push(z);
  }
  if (core.length < 20) return null;
  core.sort((a, b) => a - b);
  let top = core[core.length - 1];
  for (let i = 1; i < core.length; i++) if (core[i] - core[i - 1] > 0.5) { top = core[i - 1]; break; }
  const n = Math.max(0, Math.ceil((top - 2.8) / 0.2 - 1e-9));
  const slices = (L) => Array.from({ length: n }, (_, k) => { const h = 1.8 + 0.2 * k; return L.filter((z) => z >= h && z < h + 0.2).length; });
  const enough = n ? Math.max(1, 0.2 * percentile(slices(core), 50)) : 1, a = slices(shell).filter((v) => v >= enough).length; // stray points are not branches
  const side = new Int32Array(8); for (const [z, k] of ring) if (z >= top - 2.5 && z < top - 1) side[k]++;
  const sides = side.filter((v) => v >= 3).length; // a tree's own crown wraps it; a neighbour's reaches a lamp from one side
  const dens = (lo, hi) => core.filter((z) => z > lo && z <= hi).length / (hi - lo);
  const attached = n ? a / n : 1, end = dens(top - 0.8, top - 0.1) / Math.max(1, dens(1.6, Math.max(2, top - 0.8))), seen = far.filter((z) => z > top + 0.5).length;
  return { top, attached, is: top >= 2.8 && top <= 15 && attached <= 0.55 && end >= 0.5 && seen >= 100 && sides < 6 };
};
// OverheadIndex.shaft: does the circle go on as a clean, hollow shaft from lo to hi above breast height?
Overhead.prototype.shaft = function (x, y, a, b, R, height, lo, hi, search = false) {
  const p = this.p, up = [], dx = [], dy = [], n = Math.round((hi - lo) / 0.2);
  for (const i of this.kd.ball([x, y], R + 0.4 + Math.hypot(a, b) * hi)) {
    const u = p[3 * i + 2] - height;
    if (u >= lo && u < hi) { up.push(u); dx.push(p[3 * i] - x - a * u); dy.push(p[3 * i + 1] - y - b * u); }
  }
  let best = [0, 0, R], most = -1; // far up, look beside the axis and for a thinner trunk
  if (search) for (const thin of [0, 0.02, 0.04]) for (let i = -5; i <= 5; i++) for (let j = -5; j <= 5; j++) {
    const r = Math.max(R - thin, 0.03), sx = i * 0.03, sy = j * 0.03;
    let c = 0; for (let k = 0; k < up.length; k++) if (Math.abs(Math.hypot(dx[k] - sx, dy[k] - sy) - r) < 0.04) c++;
    if (c > most) { most = c; best = [sx, sy, r]; }
  }
  const count = new Array(n).fill(0);
  let on = 0, beside = 0, inside = 0;
  for (let k = 0; k < up.length; k++) {
    const e = Math.hypot(dx[k] - best[0], dy[k] - best[1]) - best[2];
    if (Math.abs(e) < 0.04) { on++; count[Math.min(n - 1, Math.floor((up[k] - lo) / 0.2 + 1e-9))]++; }
    if (e >= 0.04 && e < 0.14) beside++;
    if (e < -Math.max(0.04, 0.4 * R)) inside++;
  }
  return on > 0 && count.filter((c) => c >= 4).length / n >= 0.8 && on / (on + beside) >= 0.75 && inside / on <= 0.1;
};
Overhead.prototype.wall = function (x, y, radius) { // OverheadIndex.wall
  const p = this.p, id = this.kd.ball([x, y], 1.5).filter((i) => p[3 * i + 2] < 3.5), n = id.length;
  if (n < 60) return [0, 0];
  const m = Math.floor((radius + 0.08) / 0.02), dx = id.map((i) => p[3 * i] - x), dy = id.map((i) => p[3 * i + 1] - y);
  let best = 0, cells = 0;
  for (let k = 0; k < 90; k++) {
    const a = Math.PI * k / 90, c = Math.cos(a), s = Math.sin(a), N = new Int32Array(2 * m + 1), e = dx.map((v, i) => v * c + dy[i] * s);
    for (const v of e) for (let j = Math.max(0, Math.ceil((v - 0.03) / 0.02) + m); j <= Math.min(2 * m, Math.floor((v + 0.03) / 0.02) + m); j++) N[j]++;
    let q = 0; for (let j = 1; j <= 2 * m; j++) if (N[j] > N[q]) q = j;
    if (N[q] > best) { best = N[q]; const S = new Set(); e.forEach((v, i) => { if (Math.abs(v - (q - m) * 0.02) < 0.03) S.add(Math.floor((dy[i] * c - dx[i] * s) / 0.1)); }); cells = S.size; }
  }
  return [best / n, cells * 0.1];
};
function columnCheck(top, share, dbh, f) {
  if (!Number.isFinite(top) || !Number.isFinite(share) || share >= f.flag_max_crown_share) return ["", ""];
  if (top >= f.pole_min_top) return ["pole", `bare column to ${top.toFixed(1)} m with almost nothing around it (${pct(share)}): a pole or a dead snag? (or a tall trunk whose crown is above the scanner's view)`];
  if (top < f.short_max_top && dbh >= f.short_min_dbh) return ["short", `only ${top.toFixed(1)} m tall for a ${Math.round(dbh * 100)} cm DBH: a shrub, or a small tree's crown cut at breast height?`];
  return ["", ""];
}

// ------------------------------------------------------------------ the pipeline, with cached stages
class Detector {
  constructor() { this.cache = {}; }
  stage(name, key, make) { const c = this.cache[name]; if (c && c.key === key) return c.v; const v = make(); this.cache[name] = { key, v }; return v; }
  run(P, n, params, progress = () => {}) {
    const g = { ...DEFAULTS.ground, ...params.ground }, sp = { ...DEFAULTS.segment, ...params.segment }, f = { ...DEFAULTS.fit, ...params.fit }, T0 = Date.now(), time = {};
    const tick = (k, t) => (time[k] = Date.now() - t);
    let t = Date.now();
    progress("ground");
    const kg = n + JSON.stringify(g) + Math.max(4.5, sp.max_z + 0.5), gr = this.stage("ground", kg, () => {
      const m = groundModel(P, n, g), N = [], Z = [];
      let c = 0; for (let i = 0; i < n; i++) if (!m.flag[i]) c++;
      const H = new Float64Array(3 * c), raw = new Float64Array(c);
      for (let i = 0, j = 0; i < n; i++) if (!m.flag[i]) { H[3 * j] = P[3 * i]; H[3 * j + 1] = P[3 * i + 1]; raw[j] = P[3 * i + 2]; let h = raw[j] - m.at(P[3 * i], P[3 * i + 1]);
        if (h > 0.5 && h < Math.max(4.5, sp.max_z + 0.5)) h = raw[j] - m.idw(P[3 * i], P[3 * i + 1]); // exact where trunks are measured
        H[3 * j + 2] = h; j++;
      }
      return { m, H, raw, c };
    });
    tick("ground", t); t = Date.now(); progress("segment");
    const ks = kg + JSON.stringify(sp), seg = this.stage("segment", ks, () => {
      const id = []; for (let i = 0; i < gr.c; i++) { const z = gr.H[3 * i + 2]; if (z > sp.min_z && z < sp.max_z) id.push(i); }
      const S = take(gr.H, id), s = segmentTrees(S, id.length, sp), by = new Map();
      for (let i = 0; i < id.length; i++) { let a = by.get(s.lab[i]); if (!a) by.set(s.lab[i], (a = [])); a.push(i); }
      const trees = new Map(); for (const [l, a] of [...by].sort((x, y) => x[0] - y[0])) if (a.length >= sp.min_tree_points) trees.set(l, take(S, a));
      return { S, lab: s.lab, trees, voxels: s.voxels };
    });
    tick("segment", t); t = Date.now(); progress("fit");
    const over = this.stage("over", kg, () => new Overhead(gr.H, gr.raw));
    let trees = seg.trees, parent = new Map();
    if (f.split_stems) ({ trees, parent } = splitMultiStem(trees, f));
    let recs = [];
    const tryFit = (q, id, p = f) => { try { return [fitStem(q, p, id), ""]; } catch (e) { if (!(e instanceof FitError)) throw e; return [null, e.message]; } };
    const refit = (q, id, s, p = f) => tryFit(q, id, s.sparse ? p : { ...p, sparse_trunk_min_dbh: 0 }); // refit_params in robust_fit.py
    const measure = (pts, id, p) => { // _StemFitter._measure
      let [s, reason] = tryFit(pts, id, p), lift = 0;
      const first = s && [s.x, s.y, s.radius]; // overhead checks use the first fit, as in Python
      if (s && f.trunk_ground_ring) { // heights above the ground around the trunk, not above its root flare
        const o = gr.m.idw(s.x, s.y) - ringGround(gr.m, s.x, s.y, s.radius);
        if (Math.abs(o) > 0.005 && Math.abs(o) <= 0.5) {
          const q = pts.slice(); for (let i = 2; i < q.length; i += 3) q[i] += o;
          const [c] = refit(q, id, s, p);
          if (c) { s = c; pts = q; lift = o; }
        }
      }
      return { s, reason, lift, first, pts };
    };
    const unchecked = { ...f, reject_non_stems: false };
    const byShaft = (pts, id) => { // _StemFitter._by_shaft: a second look at a cluster that failed the checks
      if (!f.follow_shaft || !f.reject_non_stems || f.full_height_taper) return null;
      const m = measure(pts, id, unchecked), s = m.s;
      if (!s || s.coverage < f.one_sided_arc || s.inlierRatio < (s.coverage >= 0.7 ? 0.1 : 0.5)) return null;
      if (!over.shaft(s.x, s.y, s.a, s.b, s.radius, f.breast_height, 0.3, 1.7) || !(over.column(s.x, s.y, s.radius)[1] >= 0.5)) return null;
      if (f.reject_posts && s.dbh < 0.12) return null; // a lamp deep in a crown and a sapling look the same
      if (f.reject_posts && s.dbh < f.post_max_dbh) { const post = over.post(s.x, s.y, s.radius); if (!post || post.attached < 0.64) return null; }
      return m;
    };
    for (let [id, pts] of [...trees].sort((a, b) => a[0] - b[0])) {
      const whole = pts;
      let { s, reason, lift, first, pts: q0 } = measure(pts, id, f), followed = "", through = "";
      pts = q0;
      if (!s) { const m = byShaft(whole, id); if (m) { followed = reason; ({ s, lift, first, pts } = m); } }
      const band = bandOf(pts, f), ref = band.length ? band : pts, m = ref.length / 3;
      let x = median(Array.from({ length: m }, (_, i) => ref[3 * i])), y = median(Array.from({ length: m }, (_, i) => ref[3 * i + 1]));
      if (s) { x = s.x; y = s.y; }
      if (s && f.reject_non_stems) {
        const rc = f.reject_roof_posts ? over.roof(...first, f.breast_height + 0.5, id) : null;
        if (rc && rc.layer >= f.roof_layer_fraction && rc.span >= f.roof_min_span) { reason = `under a roof: ${pct(rc.layer)} of the material around ${rc.height.toFixed(1)} m above it lies on one smooth plane (a post of a shed, carport or pole barn?)`;
          const lo = rc.height - f.breast_height + 0.3; // a post ends at its roof, a trunk goes on
          if (f.follow_shaft && s.dbh >= 0.12 && over.shaft(s.x, s.y, s.a, s.b, s.radius, f.breast_height, lo, lo + 1, true)) through = reason; else s = null; }
        const post = s && f.reject_posts && s.dbh < f.post_max_dbh ? over.post(x, y, s.radius) : null;
        if (post && post.is) { reason = `a post, not a trunk: a bare shaft that ends abruptly at ${post.top.toFixed(1)} m (lamp, sign or signal post?)`; s = null; }
        if (s && f.reject_walls && s.coverage < 0.5) {
          const [share, len] = over.wall(x, y, s.radius);
          if (share >= 0.35 && len >= 1.1) { reason = `part of a wall: ${pct(share)} of the material around it lies on one vertical plane at least ${len.toFixed(1)} m long`; s = null; }
        }
        if (s && f.reject_roof_posts) {
          const [kind, msg] = columnCheck(...over.column(...first), s.dbh, f), act = kind === "pole" ? f.pole_action : kind === "short" ? f.short_action : "off";
          if (act === "reject") { reason = "rejected: " + msg; s = null; } else if (act === "flag") s.warnings.push(msg);
        }
      }
      if (!s && followed) reason = followed; // rejected at the second look too
      if (!s && !/^(a post|part of a wall)/.test(reason) && parent.has(id) && parent.get(id) !== id) continue; // a branch fragment split off a cluster; posts and walls stay listed
      let gz = gr.m.idw(x, y) - lift;
      if (s && f.ground_check_tolerance > 0) {
        const o = groundOffset(gr.m, x, y, gz);
        if (Math.abs(o) > f.ground_check_tolerance) {
          let c = null;
          if (f.correct_ground_offset) { // fit again with heights above the plane through the ground within 3 m
            const q = pts.slice(); for (let i = 2; i < q.length; i += 3) q[i] += o;
            [c] = refit(q, id, s, followed ? unchecked : f);
          }
          if (c) { s = c; gz -= o; x = s.x; y = s.y; s.notes.push(`ground corrected by ${(-o).toFixed(2)} m to local 3 m plane`); }
          else s.warnings.push(`ground under this stem is ${Math.abs(o).toFixed(1)} m ${o < 0 ? "below" : "above"} the ground around it`);
        }
      }
      if (s && through) s.warnings.unshift(`kept because its trunk goes on above that layer; the roof check said: ${through}`);
      if (s && followed) s.warnings.unshift(`kept because its trunk goes on above breast height as a clean, hollow shaft up to a crown; rejected at first: ${followed}`);
      const base = { followed: !!(s && (followed || through)), id, x, y, gz, nPoints: pts.length / 3, pts };
      recs.push(s ? { ...s, ...base, status: s.warnings.length ? "warning" : "ok", message: [...s.warnings, ...s.notes].join("; ") } : { ...base, status: "failed", message: reason });
    }
    const fit = recs.filter((r) => r.status !== "failed").map((r) => ({ r, s: r.nBand * r.inlierRatio })).sort((a, b) => a.r.followed - b.r.followed || b.s - a.s), drop = new Set();
    fit.forEach((a, i) => { // one stem split over two clusters: keep the better supported fit
      if (drop.has(a.r.id)) return;
      for (const b of fit.slice(i + 1)) {
        const k = a.r.method.startsWith("visible") || b.r.method.startsWith("visible") ? 1.5 : 1;
        if (!drop.has(b.r.id) && Math.hypot(a.r.x - b.r.x, a.r.y - b.r.y) < (a.r.followed !== b.r.followed ? Math.max(k * Math.max(a.r.dbh, b.r.dbh), a.r.dbh + b.r.dbh) : k * Math.max(a.r.dbh, b.r.dbh)) / 2) drop.add(b.r.id);
      }
    });
    recs = recs.filter((r) => !drop.has(r.id));
    tick("fit", t);
    return { records: recs, time: { ...time, total: Date.now() - T0 }, nGround: gr.m.count, nPoints: n, seg, clusters: seg.trees.size };
  }
}
if (typeof module !== "undefined") module.exports = { Detector, DEFAULTS, tQuantile, KD };

// ------------------------------------------------------------------ worker messages
if (typeof WorkerGlobalScope !== "undefined" && self instanceof WorkerGlobalScope) {
  let P = new Float32Array(3e6), n = 0, det = new Detector(), last = null, epoch = 0;
  self.onmessage = ({ data: m }) => {
    if (m.type === "reset") { n = 0; det = new Detector(); last = null; epoch = m.epoch; }
    else if (m.type === "points" && m.epoch === epoch) {
      if (3 * n + m.xyz.length > P.length) { const Q = new Float32Array(Math.max(P.length * 1.6, 3 * n + m.xyz.length)); Q.set(P.subarray(0, 3 * n)); P = Q; }
      P.set(m.xyz, 3 * n); n += m.xyz.length / 3;
    } else if (m.type === "detect" && m.epoch === epoch) {
      try {
        last = det.run(P, n, m.params, (stage) => postMessage({ type: "stage", stage, epoch }));
        const S = last.seg.S, cnt = S.length / 3, st = Math.max(1, Math.ceil(cnt / 220000)), k = Math.ceil(cnt / st), xyz = new Float32Array(3 * k), lab = new Int32Array(k);
        for (let i = 0, j = 0; i < cnt; i += st, j++) { xyz[3 * j] = S[3 * i]; xyz[3 * j + 1] = S[3 * i + 1]; xyz[3 * j + 2] = S[3 * i + 2]; lab[j] = last.seg.lab[i]; }
        postMessage({ type: "result", epoch, final: m.final, time: last.time, nPoints: n, nGround: last.nGround, clusters: last.clusters, records: last.records.map(({ pts, ...r }) => r), slice: xyz, labels: lab }, [xyz.buffer, lab.buffer]);
      } catch (x) { postMessage({ type: "error", epoch, final: m.final, message: x.message }); }
    } else if (m.type === "inspect") {
      const r = last && last.records.find((q) => q.id === m.id);
      if (r) { const c = r.pts.length / 3, st = Math.max(1, Math.ceil(c / 9000)), o = []; for (let i = 0; i < c; i += st) o.push(r.pts[3 * i] - r.x, r.pts[3 * i + 1] - r.y, r.pts[3 * i + 2]); postMessage({ type: "inspect", id: m.id, pts: Float32Array.from(o) }); }
    }
  };
}
