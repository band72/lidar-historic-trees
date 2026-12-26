// LiDAR ray tracer (Web Worker). The scene is the same geometry the page draws: tree variants
// (trunk and branches as tapered cylinders, foliage as porous cards) placed as instances, plus
// boxes, cylinders and rocks. The detector receives only the x, y, z of the returns.
"use strict";
const F = 11; // floats per primitive: type, then geometry
// type 0 tapered cylinder: x0 y0 z0 r0 x1 y1 z1 r1, bark depth | 1 leaf card: centre, normal, half size, porosity
// type 2 box: centre, half sizes, yaw | 3 ellipsoid: centre, radii
function bounds(p, o, b) {
  const t = p[o];
  if (t === 0) for (let d = 0; d < 3; d++) { b[d] = Math.min(p[o + 1 + d] - p[o + 4], p[o + 5 + d] - p[o + 8]) - 0.02; b[d + 3] = Math.max(p[o + 1 + d] + p[o + 4], p[o + 5 + d] + p[o + 8]) + 0.02; }
  else {
    let hx, hy, hz;
    if (t === 1) hx = hy = hz = p[o + 7];
    else if (t === 2) { const c = Math.abs(Math.cos(p[o + 7])), s = Math.abs(Math.sin(p[o + 7])); hx = p[o + 4] * c + p[o + 5] * s; hy = p[o + 4] * s + p[o + 5] * c; hz = p[o + 6]; }
    else { hx = p[o + 4]; hy = p[o + 5]; hz = p[o + 6]; }
    b[0] = p[o + 1] - hx; b[1] = p[o + 2] - hy; b[2] = p[o + 3] - hz; b[3] = p[o + 1] + hx; b[4] = p[o + 2] + hy; b[5] = p[o + 3] + hz;
  }
}
function buildBVH(B, n) { // B: 6 floats per item; returns flat nodes and the item order
  const idx = new Int32Array(n), nb = [], nc = [], b = new Float64Array(6);
  for (let i = 0; i < n; i++) idx[i] = i;
  const rec = (lo, hi) => {
    const id = nc.length / 2;
    nc.push(0, 0);
    b.set([Infinity, Infinity, Infinity, -Infinity, -Infinity, -Infinity]);
    for (let i = lo; i < hi; i++) for (let d = 0; d < 3; d++) { b[d] = Math.min(b[d], B[6 * idx[i] + d]); b[d + 3] = Math.max(b[d + 3], B[6 * idx[i] + d + 3]); }
    nb.push(...b);
    if (hi - lo <= 4) { nc[2 * id] = -(lo + 1); nc[2 * id + 1] = hi - lo; return id; }
    let ax = 0;
    for (let d = 1; d < 3; d++) if (b[d + 3] - b[d] > b[ax + 3] - b[ax]) ax = d;
    const s = Array.from(idx.subarray(lo, hi)).sort((p, q) => B[6 * p + ax] + B[6 * p + ax + 3] - B[6 * q + ax] - B[6 * q + ax + 3]);
    idx.set(s, lo);
    const m = (lo + hi) >> 1;
    rec(lo, m);
    nc[2 * id] = rec(m, hi); // the left child is always id + 1
    return id;
  };
  if (n) rec(0, n);
  return { b: Float32Array.from(nb), c: Int32Array.from(nc), idx };
}
function primBVH(p) { const n = p.length / F, B = new Float32Array(6 * n), b = [0, 0, 0, 0, 0, 0]; for (let i = 0; i < n; i++) { bounds(p, i * F, b); B.set(b, 6 * i); } return { p, ...buildBVH(B, n) }; }

const hash = (a, b, c) => { let h = Math.imul(a, 374761393) ^ Math.imul(b, 668265263) ^ Math.imul(c, 2147483647); h = Math.imul(h ^ (h >>> 13), 1274126177); return ((h ^ (h >>> 16)) >>> 0) / 4294967296; };
function hitPrim(p, o, ox, oy, oz, dx, dy, dz, tmax) {
  const t = p[o];
  if (t === 1) {
    const dn = dx * p[o + 4] + dy * p[o + 5] + dz * p[o + 6];
    if (Math.abs(dn) < 1e-6) return tmax;
    const cx = p[o + 1] - ox, cy = p[o + 2] - oy, cz = p[o + 3] - oz, u = (cx * p[o + 4] + cy * p[o + 5] + cz * p[o + 6]) / dn;
    if (u <= 1e-3 || u >= tmax) return tmax;
    const x = u * dx - cx, y = u * dy - cy, z = u * dz - cz;
    if (x * x + y * y + z * z > p[o + 7] * p[o + 7]) return tmax;
    return hash(Math.round((x + o) * 22), Math.round((y - o) * 22), Math.round(z * 22)) < p[o + 8] ? u : tmax; // gaps between leaves
  }
  if (t === 0) {
    const ax = p[o + 5] - p[o + 1], ay = p[o + 6] - p[o + 2], az = p[o + 7] - p[o + 3], L = Math.sqrt(ax * ax + ay * ay + az * az) || 1e-9, ux = ax / L, uy = ay / L, uz = az / L;
    const k = (p[o + 8] - p[o + 4]) / L, wx = ox - p[o + 1], wy = oy - p[o + 2], wz = oz - p[o + 3];
    const m = wx * ux + wy * uy + wz * uz, n = dx * ux + dy * uy + dz * uz, R = p[o + 4] + k * m;
    const a = 1 - n * n - k * k * n * n, b = wx * dx + wy * dy + wz * dz - m * n - k * n * R, c = wx * wx + wy * wy + wz * wz - m * m - R * R, D = b * b - a * c;
    if (D <= 0 || Math.abs(a) < 1e-9) return tmax;
    let u = (-b - Math.sqrt(D)) / a;
    const h = m + n * u;
    if (u <= 1e-3 || u >= tmax || h < 0 || h > L) return tmax;
    if (p[o + 9]) { // furrowed bark: a few mm of relief around and along the trunk
      const x = wx + dx * u - ux * h, y = wy + dy * u - uy * h, th = Math.atan2(y, x), z = oz + dz * u;
      u -= p[o + 9] * (0.6 * Math.sin(th * 17 + 3 * Math.sin(z * 2.1)) + 0.4 * Math.sin(th * 29 + z * 5));
    }
    return u;
  }
  if (t === 2) {
    const c = Math.cos(p[o + 7]), s = Math.sin(p[o + 7]), qx = ox - p[o + 1], qy = oy - p[o + 2];
    const O = [qx * c + qy * s, -qx * s + qy * c, oz - p[o + 3]], V = [dx * c + dy * s, -dx * s + dy * c, dz];
    let lo = 1e-3, hi = tmax;
    for (let d = 0; d < 3; d++) {
      const i = 1 / (V[d] || 1e-12), e = p[o + 4 + d], q = (-e - O[d]) * i, w = (e - O[d]) * i;
      lo = Math.max(lo, Math.min(q, w)); hi = Math.min(hi, Math.max(q, w));
    }
    return lo < hi && lo > 1e-3 ? lo : tmax;
  }
  const a0 = p[o + 4], b0 = p[o + 5], c0 = p[o + 6], x = (ox - p[o + 1]) / a0, y = (oy - p[o + 2]) / b0, z = (oz - p[o + 3]) / c0, X = dx / a0, Y = dy / b0, Z = dz / c0;
  const A = X * X + Y * Y + Z * Z, Bq = x * X + y * Y + z * Z, D = Bq * Bq - A * (x * x + y * y + z * z - 1);
  if (D <= 0) return tmax;
  const u = (-Bq - Math.sqrt(D)) / A;
  return u > 1e-3 && u < tmax ? u : tmax;
}
const box = (b, i, ox, oy, oz, ix, iy, iz, tmax) => {
  const o = 6 * i;
  let a = (b[o] - ox) * ix, c = (b[o + 3] - ox) * ix, lo = Math.min(a, c), hi = Math.max(a, c);
  a = (b[o + 1] - oy) * iy; c = (b[o + 4] - oy) * iy; lo = Math.max(lo, Math.min(a, c)); hi = Math.min(hi, Math.max(a, c));
  a = (b[o + 2] - oz) * iz; c = (b[o + 5] - oz) * iz; lo = Math.max(lo, Math.min(a, c)); hi = Math.min(hi, Math.max(a, c));
  return hi >= Math.max(lo, 0) && lo < tmax ? lo : Infinity;
};
let hitType = -1;
const stA = new Int32Array(128), stB = new Int32Array(128);
function traceBVH(g, ox, oy, oz, dx, dy, dz, tmax) {
  if (!g.c.length) return tmax;
  const ix = 1 / (dx || 1e-12), iy = 1 / (dy || 1e-12), iz = 1 / (dz || 1e-12);
  let s = 0; stB[s++] = 0;
  while (s) {
    const i = stB[--s];
    if (box(g.b, i, ox, oy, oz, ix, iy, iz, tmax) === Infinity) continue;
    const a = g.c[2 * i];
    if (a < 0) { for (let j = -a - 1, e = j + g.c[2 * i + 1]; j < e; j++) { const o = g.idx[j] * F, t = hitPrim(g.p, o, ox, oy, oz, dx, dy, dz, tmax); if (t < tmax) { tmax = t; hitType = g.p[o]; } } }
    else { stB[s++] = a; stB[s++] = i + 1; }
  }
  return tmax;
}
let W = null;
function setScene(m) {
  const variants = m.variants.map(primBVH), statics = primBVH(m.statics), I = m.instances, n = I.length / 7, B = new Float32Array(6 * n);
  for (let i = 0; i < n; i++) { // instance: variant, x, y, z, yaw, scale, unused
    const [v, x, y, z, , s] = I.subarray(7 * i, 7 * i + 7), b = variants[v].b, r = s * Math.hypot(Math.max(-b[0], b[3]), Math.max(-b[1], b[4]));
    B.set([x - r, y - r, z + s * b[2], x + r, y + r, z + s * b[5]], 6 * i);
  }
  W = { variants, statics, I, top: buildBVH(B, n), T: m.terrain };
}
function terrain(x, y) {
  const { h, n, size, ext } = W.T, u = Math.min(Math.max((x + ext) / size, 0), n - 1.001), v = Math.min(Math.max((y + ext) / size, 0), n - 1.001), c = u | 0, r = v | 0, a = u - c, b = v - r, o = r * n + c;
  return (h[o] * (1 - a) + h[o + 1] * a) * (1 - b) + (h[o + n] * (1 - a) + h[o + n + 1] * a) * b;
}
function trace(ox, oy, oz, dx, dy, dz, tmax) {
  hitType = -1;
  let t = traceBVH(W.statics, ox, oy, oz, dx, dy, dz, tmax);
  const g = W.top, ix = 1 / (dx || 1e-12), iy = 1 / (dy || 1e-12), iz = 1 / (dz || 1e-12);
  let s = 0; if (g.c.length) stA[s++] = 0;
  while (s) {
    const i = stA[--s];
    if (box(g.b, i, ox, oy, oz, ix, iy, iz, t) === Infinity) continue;
    const a = g.c[2 * i];
    if (a >= 0) { stA[s++] = a; stA[s++] = i + 1; continue; }
    for (let j = -a - 1, e = j + g.c[2 * i + 1]; j < e; j++) {
      const o = 7 * g.idx[j], I = W.I, c = Math.cos(I[o + 4]), q = Math.sin(I[o + 4]), k = 1 / I[o + 5], x = (ox - I[o + 1]) * k, y = (oy - I[o + 2]) * k;
      t = traceBVH(W.variants[I[o]], x * c + y * q, -x * q + y * c, (oz - I[o + 3]) * k, dx * c + dy * q, -dx * q + dy * c, dz, t * k) / k;
    }
  }
  // terrain height field: march, then bisect
  if (dz < 0.35) {
    let a = 0, u = 0;
    while (u < t) {
      const gap = oz + dz * u - terrain(ox + dx * u, oy + dy * u);
      if (gap <= 0) { let lo = a, hi = u; for (let i = 0; i < 14; i++) { const m = (lo + hi) / 2; if (oz + dz * m > terrain(ox + dx * m, oy + dy * m)) lo = m; else hi = m; } if (hi < t) { t = hi; hitType = 4; } break; }
      a = u; u += Math.max(0.04, gap * 0.75);
      if (oz + dz * u > W.T.max + 0.5 && dz >= 0) break;
    }
  }
  return t;
}
const gauss = () => Math.sqrt(-2 * Math.log(1 - Math.random())) * Math.cos(2 * Math.PI * Math.random());
// one sweep between two poses; returns xyz, hit type per point
function scan(m) {
  const { a, b, rays, s } = m, cap = rays * s.returns, xyz = new Float32Array(3 * cap), kind = new Uint8Array(cap), R = Math.PI / 180;
  let n = 0;
  for (let i = 0; i < rays; i++) {
    const f = (i + Math.random()) / rays, ox = a.x + (b.x - a.x) * f, oy = a.y + (b.y - a.y) * f, oz = a.z + (b.z - a.z) * f;
    let dx, dy, dz;
    if (s.kind === "rover") { // spinning multi-beam scanner on the mast
      const beam = (i % s.beams) / Math.max(1, s.beams - 1), el = (s.tilt - s.fov / 2 + s.fov * beam) * R, az = a.spin + (b.spin - a.spin) * f;
      dx = Math.cos(el) * Math.cos(az); dy = Math.cos(el) * Math.sin(az); dz = Math.sin(el);
    } else { // drone: swath across the flight line, looking down, with a little forward/back tilt
      const sw = (Math.random() - 0.5) * s.fov * R, fw = (Math.random() - 0.5) * 0.35 * s.fov * R, h = a.yaw;
      const l = Math.tan(sw), g = Math.tan(fw), q = 1 / Math.hypot(l, g, 1);
      dx = (g * Math.cos(h) - l * Math.sin(h)) * q; dy = (g * Math.sin(h) + l * Math.cos(h)) * q; dz = -q;
    }
    let base = 0, x = ox, y = oy, z = oz;
    for (let r = 0; r < s.returns; r++) {
      const left = s.range - base, t = trace(x, y, z, dx, dy, dz, left);
      if (t >= left) break;
      base += t;
      if (Math.abs(ox + dx * base) < W.T.half && Math.abs(oy + dy * base) < W.T.half) {
        const d = base + gauss() * s.noise;
        xyz[3 * n] = ox + dx * d + a.ex + (b.ex - a.ex) * f; xyz[3 * n + 1] = oy + dy * d + a.ey + (b.ey - a.ey) * f; xyz[3 * n + 2] = oz + dz * d; kind[n++] = hitType;
      }
      if (hitType !== 1) break; // only foliage lets part of the pulse through
      x = ox + dx * (base += 0.12); y = oy + dy * base; z = oz + dz * base;
    }
  }
  return { xyz: xyz.slice(0, 3 * n), kind: kind.slice(0, n) };
}
if (typeof module !== "undefined") module.exports = { setScene, scan, trace, F };
if (typeof WorkerGlobalScope !== "undefined" && self instanceof WorkerGlobalScope) self.onmessage = ({ data: m }) => {
  if (m.type === "scene") { setScene(m); postMessage({ type: "ready", epoch: m.epoch }); }
  else { const r = scan(m); postMessage({ type: "points", epoch: m.epoch, who: m.s.kind, ...r }, [r.xyz.buffer, r.kind.buffer]); }
};
