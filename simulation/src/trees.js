// Procedural trees. Each variant yields one geometry for drawing and the matching primitives for
// the ray tracer, so what the scanner measures is what you see. Units: metres, z up, base at 0.
import * as THREE from "three";

export function rng(seed) {
  let s = seed >>> 0 || 1;
  const f = () => { s = (s + 0x6d2b79f5) >>> 0; let t = Math.imul(s ^ (s >>> 15), 1 | s); t = (t + Math.imul(t ^ (t >>> 7), 61 | t)) ^ t; return ((t ^ (t >>> 14)) >>> 0) / 4294967296; };
  f.r = (a, b) => a + (b - a) * f();
  f.pick = (a) => a[(f() * a.length) | 0];
  return f;
}
// H height, D trunk diameter at 1.3 m, base = crown base / height, R crown radius
export const SPECIES = {
  oak: { name: "Live oak", H: [11, 15], D: [0.5, 0.85], base: 0.24, R: 0.5, n: 15, up: [0.15, 0.95], curve: 0.25, shape: (u) => Math.sqrt(Math.max(0, 1 - (u * 0.95) ** 2)) * 0.95 + 0.12, sub: 7, leaf: 0.5, bark: "oak", card: "broad", lean: 0.05, top: 0.62, col: "#5f7d33", cards: 5 },
  maple: { name: "Maple", H: [12, 17], D: [0.28, 0.5], base: 0.22, R: 0.29, n: 24, up: [0.35, 1.1], curve: 0.2, shape: (u) => Math.sin(Math.PI * (0.18 + 0.78 * u)) ** 0.7, sub: 6, leaf: 0.46, bark: "smooth", card: "maple", lean: 0.03, top: 0.86, col: "#6f9338", cards: 4 },
  pine: { name: "Slash pine", H: [17, 23], D: [0.26, 0.46], base: 0.55, R: 0.17, n: 24, up: [0.0, 0.75], curve: 0.4, shape: (u) => 0.55 + 0.6 * Math.sin(Math.PI * Math.min(1, 0.25 + u * 0.72)), sub: 5, leaf: 0.44, bark: "pine", card: "needle", lean: 0.03, top: 0.95, col: "#57793f", cards: 4 },
  spruce: { name: "Spruce", H: [13, 19], D: [0.22, 0.4], base: 0.16, R: 0.19, n: 62, up: [-0.25, 0.3], curve: -0.1, shape: (u) => 1.05 - u, sub: 5, leaf: 0.38, bark: "smooth", card: "needle", lean: 0.015, top: 0.98, col: "#3f6143", cards: 3 },
  birch: { name: "Birch", H: [11, 16], D: [0.14, 0.26], base: 0.3, R: 0.19, n: 22, up: [0.5, 1.15], curve: -0.35, shape: (u) => Math.sin(Math.PI * (0.2 + 0.72 * u)) ** 0.8, sub: 5, leaf: 0.38, bark: "birch", card: "small", lean: 0.05, top: 0.93, col: "#88a344", cards: 4 },
  palm: { name: "Sabal palm", H: [7, 11], D: [0.28, 0.38], palm: true, bark: "palm", card: "frond", lean: 0.07, col: "#7c9a45" },
};
const V = (x, y, z) => new THREE.Vector3(x, y, z);

export function growTree(kind, seed, density = 1) {
  const sp = SPECIES[kind], R = rng(seed), H = R.r(...sp.H), D = R.r(...sp.D), prims = [], tubes = [], leaves = [];
  const la = R.r(0, 6.283), lean = sp.lean * R.r(0.3, 1), wob = R.r(0, 6.283), topZ = H * (sp.palm ? 0.86 : sp.top);
  const radius = (z) => { // equals D / 2 at breast height
    if (sp.palm) return D / 2 * (1 + 0.35 * Math.exp(-z / 0.25) - 0.12 * (z / topZ));
    const up = Math.max(0, (z - 1.3) / (topZ - 1.3));
    return D / 2 * (z < 1.3 ? 1 + 0.05 * (1.3 - z) + 0.55 * Math.exp(-z / 0.2) : Math.max(0.06, Math.pow(1 - up, 0.75)));
  };
  const at = (z) => { const u = z / H; return V(Math.cos(la) * lean * z + 0.012 * H * (Math.sin(u * 7 + wob) - Math.sin(wob)) * u, Math.sin(la) * lean * z + 0.012 * H * (Math.cos(u * 6 + wob) - Math.cos(wob)) * u, z); };
  const zs = [-0.25, 0, 0.12, 0.3, 0.6, 1.3, 2.1, 3];
  for (let z = 3; z < topZ; ) { z += Math.max(0.8, H * 0.07); zs.push(Math.min(z, topZ)); }
  tubes.push({ pts: zs.map(at), rad: zs.map(radius), sides: 20, bark: sp.palm ? 0.004 : D * 0.012 });
  const leaf = (p, size, n) => leaves.push({ p, size, n: n || V(R() - 0.5, R() - 0.5, R() * 0.9 + 0.15).normalize(), a: R() * 6.283 });

  if (sp.palm) {
    const c = at(topZ), nf = Math.round(34 * Math.sqrt(density));
    for (let i = 0; i < nf; i++) {
      const az = i * 2.39996 + R.r(-0.2, 0.2), el = 1.25 - 2.0 * (i / nf), L = R.r(1.5, 2.2), pts = [], q = c.clone();
      for (let k = 0; k <= 5; k++) { const e = el - 0.26 * k; pts.push(q.clone()); q.add(V(Math.cos(az) * Math.cos(e), Math.sin(az) * Math.cos(e), Math.sin(e)).multiplyScalar(L / 5)); }
      tubes.push({ pts, rad: pts.map((_, k) => 0.022 - 0.0035 * k), sides: 4 });
      for (let k = 2; k <= 5; k++) for (let j = 0; j < 2; j++) leaf(pts[k].clone().add(V(R.r(-0.1, 0.1), R.r(-0.1, 0.1), 0)), 0.36 + 0.06 * k, V(-Math.cos(az) * Math.sin(el - 0.26 * k) + R.r(-0.35, 0.35), -Math.sin(az) * Math.sin(el - 0.26 * k) + R.r(-0.35, 0.35), 1).normalize());
    }
  } else {
    const RC = H * sp.R, z0 = H * sp.base, card = Math.max(1, Math.round(sp.cards * density));
    const branch = (o, dir, len, r0, depth) => {
      const nseg = depth ? 3 : 5, pts = [o.clone()], q = o.clone(), d = dir.clone();
      for (let k = 0; k < nseg; k++) { d.add(V(R.r(-0.16, 0.16), R.r(-0.16, 0.16), sp.curve * (depth ? 0.5 : 0.3) + R.r(-0.08, 0.08))).normalize(); q.addScaledVector(d, len / nseg); pts.push(q.clone()); }
      tubes.push({ pts, rad: pts.map((_, k) => Math.max(0.006, r0 * (1 - 0.82 * k / nseg))), sides: depth ? 4 : 7 });
      return { pts, d };
    };
    for (let i = 0; i < sp.n; i++) {
      const u = (i + R.r(0, 0.8)) / sp.n, z = z0 + (topZ - z0) * u, o = at(z), az = i * 2.39996 + R.r(-0.35, 0.35), el = sp.up[0] + (sp.up[1] - sp.up[0]) * u + R.r(-0.12, 0.12);
      const len = Math.max(0.5, RC * sp.shape(u) * R.r(0.82, 1.12)), b = branch(o, V(Math.cos(az) * Math.cos(el), Math.sin(az) * Math.cos(el), Math.sin(el)), len, Math.min(radius(z) * 0.62, 0.012 + len * 0.021), 0);
      const ns = Math.max(3, Math.round(sp.sub * (0.5 + len / RC * 0.7)));
      for (let k = 0; k < ns; k++) {
        const f = 0.28 + 0.72 * (k + R.r(0, 0.7)) / ns, j = Math.min(4, Math.floor(f * 5)), p = b.pts[j].clone().lerp(b.pts[j + 1], Math.min(1, f * 5 - j)), dir = b.pts[j + 1].clone().sub(b.pts[j]).normalize(), side = V(-dir.y, dir.x, 0).normalize().multiplyScalar((k % 2 ? 1 : -1) * R.r(0.6, 1.1));
        const s = branch(p, dir.add(side).add(V(0, 0, R.r(-0.15, 0.45))).normalize(), len * R.r(0.24, 0.42), 0.006 + len * 0.004, 1);
        for (let m = 1; m <= 3; m++) for (let c = 0; c < card; c++) if (R() < 0.62 + 0.13 * m) leaf(s.pts[m].clone().add(V(R.r(-0.36, 0.36), R.r(-0.36, 0.36), R.r(-0.25, 0.28))), sp.leaf * R.r(0.75, 1.2), kind === "spruce" ? V(R.r(-0.4, 0.4), R.r(-0.4, 0.4), 1).normalize() : null);
      }
      for (let c = 0; c < card * 2; c++) leaf(b.pts[5].clone().add(V(R.r(-0.4, 0.4), R.r(-0.4, 0.4), R.r(-0.25, 0.35))), sp.leaf * R.r(0.8, 1.2));
    }
    for (let c = 0; c < card * 6; c++) leaf(at(topZ).add(V(R.r(-0.6, 0.6), R.r(-0.6, 0.6), R.r(-0.7, 0.55))), sp.leaf);
  }
  // ---- ray-tracer primitives
  for (const t of tubes) for (let k = 0; k + 1 < t.pts.length; k++) prims.push(0, ...t.pts[k].toArray(), t.rad[k], ...t.pts[k + 1].toArray(), t.rad[k + 1], t.bark || 0, 0);
  for (const l of leaves) prims.push(1, ...l.p.toArray(), ...l.n.toArray(), l.size, 0.5, 0, 0);
  let RCr = 0; for (const l of leaves) RCr = Math.max(RCr, Math.hypot(l.p.x, l.p.y));
  const bh = at(1.3);
  const T = tubes[0], radiusAt = (z) => { let k = 1; while (k < zs.length - 1 && zs[k] < z) k++; const f = (z - zs[k - 1]) / (zs[k] - zs[k - 1]); return T.rad[k - 1] + (T.rad[k] - T.rad[k - 1]) * f; };
  return { kind, H, D, radiusAt, axisAt: (z) => at(z).toArray(), crown: RCr, at13: [bh.x, bh.y], prims: Float32Array.from(prims), wood: woodGeometry(tubes), leaves: leafGeometry(leaves, at(sp.palm ? topZ : H * 0.55)) };
}
export function woodGeometry(tubes) {
  const pos = [], nor = [], uv = [], idx = [];
  for (const t of tubes) {
    const n = t.sides, start = pos.length / 3, X = V(1, 0, 0), d = V(0, 0, 1), a = V(0, 0, 0), b = V(0, 0, 0);
    let len = 0;
    t.pts.forEach((p, k) => {
      const q = t.pts[Math.min(k + 1, t.pts.length - 1)], o = t.pts[Math.max(k - 1, 0)];
      d.copy(q).sub(o).normalize();
      a.crossVectors(Math.abs(d.x) < 0.9 ? X : V(0, 1, 0), d).normalize(); b.crossVectors(d, a);
      if (k) len += p.distanceTo(o);
      for (let s = 0; s <= n; s++) {
        const th = s / n * 2 * Math.PI, c = Math.cos(th), e = Math.sin(th), nx = a.x * c + b.x * e, ny = a.y * c + b.y * e, nz = a.z * c + b.z * e, r = t.rad[k];
        pos.push(p.x + nx * r, p.y + ny * r, p.z + nz * r); nor.push(nx, ny, nz); uv.push(s / n * Math.max(1, Math.round(t.rad[0] * 9)), len * 0.9);
      }
      if (k) for (let s = 0; s < n; s++) { const u = start + (k - 1) * (n + 1) + s, v = u + n + 1; idx.push(u, u + 1, v, u + 1, v + 1, v); }
    });
  }
  return geo(pos, nor, uv, idx);
}
export function leafGeometry(leaves, centre) {
  const pos = [], nor = [], uv = [], idx = [], a = V(0, 0, 0), b = V(0, 0, 0), m = V(0, 0, 0);
  leaves.forEach((l, i) => {
    a.crossVectors(Math.abs(l.n.z) < 0.9 ? V(0, 0, 1) : V(1, 0, 0), l.n).normalize(); b.crossVectors(l.n, a);
    const c = Math.cos(l.a) * l.size, s = Math.sin(l.a) * l.size;
    // shade each card as part of the whole crown, which makes the canopy look round and full
    m.copy(l.p).sub(centre).normalize().multiplyScalar(0.85).addScaledVector(l.n, 0.35).add(V(0, 0, 0.25)).normalize();
    for (const [u, v] of [[-1, -1], [1, -1], [1, 1], [-1, 1]]) {
      const x = u * c - v * s, y = u * s + v * c;
      pos.push(l.p.x + a.x * x + b.x * y, l.p.y + a.y * x + b.y * y, l.p.z + a.z * x + b.z * y); nor.push(m.x, m.y, m.z); uv.push((u + 1) / 2, (v + 1) / 2);
    }
    idx.push(4 * i, 4 * i + 1, 4 * i + 2, 4 * i, 4 * i + 2, 4 * i + 3);
  });
  return geo(pos, nor, uv, idx);
}
export function geo(pos, nor, uv, idx) {
  const g = new THREE.BufferGeometry();
  g.setAttribute("position", new THREE.Float32BufferAttribute(pos, 3)); g.setAttribute("normal", new THREE.Float32BufferAttribute(nor, 3));
  if (uv) g.setAttribute("uv", new THREE.Float32BufferAttribute(uv, 2));
  g.setIndex(idx);
  return g;
}

// ---------------------------------------------------------------- painted textures
export function canvasTex(w, h, draw, rep, colour = true) {
  const c = document.createElement("canvas"); c.width = w; c.height = h;
  draw(c.getContext("2d"), w, h);
  const t = new THREE.CanvasTexture(c);
  t.wrapS = t.wrapT = THREE.RepeatWrapping; t.anisotropy = 8;
  if (rep) t.repeat.set(...rep);
  if (colour) t.colorSpace = THREE.SRGBColorSpace;
  return t;
}
export function speckle(g, w, h, base, cols, n, lo, hi, R, stretch = 1) {
  g.fillStyle = base; g.fillRect(0, 0, w, h);
  for (let i = 0; i < n; i++) {
    const x = R() * w, y = R() * h, s = R.r(lo, hi);
    g.globalAlpha = R.r(0.12, 0.6); g.fillStyle = R.pick(cols);
    for (const [a, b] of [[0, 0], [w, 0], [-w, 0], [0, h], [0, -h]]) { g.beginPath(); g.ellipse(x + a, y + b, s, s * stretch, R() * (stretch === 1 ? 3 : 0.15), 0, 7); g.fill(); }
  }
  g.globalAlpha = 1;
}
export function barkTex(kind) {
  const R = rng(kind.length * 77);
  const P = { oak: ["#6e6253", ["#2e271f", "#8d8171", "#4c4236", "#9b907f"]], pine: ["#8a5f45", ["#4a2f20", "#b07f5f", "#6b4430", "#c39674"]], smooth: ["#827a6d", ["#5b5449", "#a39b8c", "#6f675b"]], birch: ["#e4e0d6", ["#ffffff", "#d3cdbf", "#c4bdb0"]], palm: ["#8c7f6c", ["#5a5041", "#a99b86", "#6d6252"]] }[kind];
  return canvasTex(256, 512, (g, w, h) => {
    speckle(g, w, h, P[0], P[1], 900, 1, 6, R, kind === "birch" ? 0.25 : 3.5);
    if (kind === "birch") for (let i = 0; i < 70; i++) { g.fillStyle = "#2b2723"; g.globalAlpha = R.r(0.5, 0.95); g.beginPath(); g.ellipse(R() * w, R() * h, R.r(5, 34), R.r(1, 4), R.r(-0.08, 0.08), 0, 7); g.fill(); }
    else if (kind === "palm") for (let y = 0; y < h; y += 20) { g.fillStyle = "#4d4437"; g.globalAlpha = 0.6; g.fillRect(0, y + R.r(-2, 2), w, 4); }
    else for (let i = 0; i < (kind === "smooth" ? 24 : 58); i++) { // furrows, or pine plates
      let x = R() * w, y = R() * h; g.strokeStyle = P[1][0]; g.globalAlpha = kind === "smooth" ? 0.3 : 0.7; g.lineWidth = R.r(1.5, kind === "smooth" ? 2.5 : 5.5); g.beginPath(); g.moveTo(x, y);
      for (let k = 0; k < 7; k++) { x += R.r(-11, 11); y += R.r(12, 34); g.lineTo(x, y); }
      g.stroke();
    }
    g.globalAlpha = 1;
  });
}
export function leafTex(kind, colour) {
  const R = rng(kind.length * 31 + 5), base = new THREE.Color(colour);
  const tone = (g) => { const c = base.clone().offsetHSL(R.r(-0.025, 0.02), R.r(-0.08, 0.08), R.r(-0.1, 0.09)); g.fillStyle = g.strokeStyle = "#" + c.getHexString(); };
  return canvasTex(256, 256, (g, w) => {
    g.translate(w / 2, w / 2);
    if (kind === "frond") {
      g.lineCap = "round";
      for (let i = 0; i < 46; i++) { const a = i / 46 * 6.283 + R.r(-0.05, 0.05); tone(g); g.lineWidth = R.r(4, 7); g.beginPath(); g.moveTo(0, 0); g.quadraticCurveTo(Math.cos(a) * 60, Math.sin(a) * 60, Math.cos(a + 0.12) * R.r(95, 125), Math.sin(a + 0.12) * R.r(95, 125)); g.stroke(); }
      return;
    }
    if (kind === "needle") {
      for (let t = 0; t < 15; t++) { const a = R() * 6.283, d = R.r(0, 88), x = Math.cos(a) * d, y = Math.sin(a) * d; for (let i = 0; i < 46; i++) { const q = R() * 6.283, l = R.r(16, 36); tone(g); g.lineWidth = R.r(1.8, 3.2); g.beginPath(); g.moveTo(x, y); g.lineTo(x + Math.cos(q) * l, y + Math.sin(q) * l); g.stroke(); } }
      return;
    }
    const n = kind === "small" ? 105 : kind === "maple" ? 58 : 84;
    for (let i = 0; i < n; i++) {
      const a = R() * 6.283, d = Math.sqrt(R()) * 104, s = kind === "small" ? R.r(7, 11) : kind === "maple" ? R.r(12, 19) : R.r(9, 15);
      g.save(); g.translate(Math.cos(a) * d, Math.sin(a) * d); g.rotate(R() * 6.283); tone(g); g.beginPath();
      if (kind === "maple") for (let k = 0; k < 10; k++) { const q = k / 10 * 6.283, r = k % 2 ? s * 0.5 : s * (k === 0 ? 1.15 : 1); g.lineTo(Math.cos(q) * r, Math.sin(q) * r); }
      else { g.moveTo(-s, 0); g.quadraticCurveTo(0, -s * 0.85, s, 0); g.quadraticCurveTo(0, s * 0.85, -s, 0); }
      g.fill(); g.globalAlpha = 0.28; g.strokeStyle = "#e9f0b8"; g.lineWidth = 1; g.beginPath(); g.moveTo(-s * 0.8, 0); g.lineTo(s * 0.8, 0); g.stroke();
      g.restore();
    }
  });
}
