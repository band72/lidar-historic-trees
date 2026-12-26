// The three areas (forest, park, city), the vehicles and the route planner.
import * as THREE from "three";
import { rng, growTree, SPECIES, woodGeometry, leafGeometry, canvasTex, speckle, barkTex, leafTex } from "./trees.js";

export const HALF = 32; // the surveyed site is 64 x 64 m
const EXT = 64, GN = 257, CELL = 2 * EXT / (GN - 1), V = (x, y, z) => new THREE.Vector3(x, y, z);
export const AREAS = {
  forest: { name: "Forest", trees: 115, spacing: 2.4, mix: { pine: 5, oak: 2, maple: 2, spruce: 2, birch: 2 }, relief: 1.6, under: 1, sky: [0x6fa3cf, 0xdfe6dc], fog: 0.007 },
  park: { name: "Park", trees: 38, spacing: 5.5, mix: { oak: 4, maple: 3, palm: 2, birch: 2, pine: 1 }, relief: 0.8, under: 0.5, sky: [0x4f94d4, 0xdce9ee], fog: 0.0055 },
  city: { name: "City", trees: 34, spacing: 5.0, mix: { maple: 4, palm: 2, oak: 2, birch: 1 }, relief: 0, under: 0.3, sky: [0x6a9cc9, 0xe6e4dc], fog: 0.0055 },
};
const cache = new Map();
const memo = (k, f) => { if (!cache.has(k)) cache.set(k, f()); return cache.get(k); };
export const wind = { value: 0 };

function leafMaterial(card, colour) {
  return memo("leafmat" + card + colour, () => {
    const m = new THREE.MeshLambertMaterial({ map: leafTex(card, colour), alphaTest: 0.42, side: THREE.DoubleSide });
    m.onBeforeCompile = (s) => {
      s.uniforms.wind = wind;
      s.vertexShader = "uniform float wind;\n" + s.vertexShader.replace("#include <begin_vertex>", `#include <begin_vertex>
        float sw = sin(wind * 1.4 + position.x * 1.7 + position.z) + 0.5 * sin(wind * 3.1 + position.y * 3.0);
        transformed.xy += sw * 0.018 * smoothstep(0.0, 6.0, position.z);`);
      // both faces use the crown normal, and light passes through the leaves a little
      s.fragmentShader = s.fragmentShader.replace("#include <normal_fragment_begin>", "vec3 normal = normalize(vNormal); vec3 nonPerturbedNormal = normal;")
        .replace("#include <opaque_fragment>", "outgoingLight += diffuseColor.rgb * vec3(0.10, 0.12, 0.03);\n#include <opaque_fragment>");
    };
    return m;
  });
}
const std = (o) => new THREE.MeshStandardMaterial({ roughness: 0.9, ...o });
const bark = (k) => memo("bark" + k, () => { const t = barkTex(k); return std({ map: t, bumpMap: t, bumpScale: k === "birch" ? 0.6 : 2.5 }); });
const MAT = {
  concrete: () => std({ map: canvasTex(256, 256, (g, w, h) => { speckle(g, w, h, "#b3afa6", ["#8f8b82", "#cbc7bd", "#a39f95"], 1500, 0.5, 2.5, rng(3)); g.strokeStyle = "#77736b"; g.lineWidth = 3; g.strokeRect(0, 0, w, h); }, [1, 1]) }),
  metal: () => std({ color: 0x3b4247, roughness: 0.45, metalness: 0.7 }), wood: () => std({ color: 0x9a6b42 }), darkwood: () => std({ color: 0x5b4330 }), roof: () => std({ color: 0x6e3b30, roughness: 0.75 }),
  white: () => std({ color: 0xe9e7df }), glass: () => std({ color: 0x223038, roughness: 0.12, metalness: 0.6 }), rubber: () => std({ color: 0x17181a }), lamp: () => std({ color: 0xfff3cf, emissive: 0xffe9b0, emissiveIntensity: 0.35 }),
  red: () => std({ color: 0xb3261e, roughness: 0.5 }), yellow: () => std({ color: 0xe0a92a, roughness: 0.6 }), green: () => std({ color: 0x24573d, roughness: 0.6 }), blue: () => std({ color: 0x2c4f7c, roughness: 0.45 }), skin: () => std({ color: 0xa9765a }),
  rock: () => std({ map: canvasTex(256, 256, (g, w, h) => speckle(g, w, h, "#87867f", ["#5f5e58", "#a5a49b", "#6f7a5b"], 700, 1, 8, rng(8))) }), soil: () => std({ color: 0x4a3a2b }),
  paint0: () => std({ color: 0xa8231c, roughness: 0.3, metalness: 0.4 }), paint1: () => std({ color: 0xd8dadb, roughness: 0.3, metalness: 0.4 }), paint2: () => std({ color: 0x23415f, roughness: 0.3, metalness: 0.4 }), paint3: () => std({ color: 0x2b2d2f, roughness: 0.3, metalness: 0.4 }),
};
const mat = (k) => memo("mat" + k, MAT[k]);

export function buildWorld(area, opt) {
  const A = AREAS[area], R = rng(opt.seed * 7919 + area.length * 101), group = new THREE.Group(), statics = [], obst = [], inst = [], variants = [], kinds = [], truth = [], dispose = [];
  const boxes = {}, cyls = {}, balls = {};
  const S1 = R() * 6, S2 = R() * 6;
  const relief = opt.relief;
  const ground = (x, y) => {
    if (area === "city") return 0;
    let h = relief * (Math.sin(x * 0.055 + S1) * Math.cos(y * 0.047 + S2) + 0.35 * Math.sin(x * 0.13 + y * 0.09 + S2) + 0.05 * Math.sin(x * 0.9) * Math.sin(y * 0.8));
    if (area === "park") { const d = Math.hypot((x + 15) / 8, (y - 14) / 5.5); h = h * 0.6 + (d < 1.5 ? -0.55 * (1 - THREE.MathUtils.smoothstep(d, 0.7, 1.5)) : 0); }
    return h;
  };
  const H = new Float32Array(GN * GN);
  let hmax = -1e9;
  for (let r = 0; r < GN; r++) for (let c = 0; c < GN; c++) { const h = ground(c * CELL - EXT, r * CELL - EXT); H[r * GN + c] = h; hmax = Math.max(hmax, h); }
  const terrainAt = (x, y) => { const u = Math.min(Math.max((x + EXT) / CELL, 0), GN - 1.001), v = Math.min(Math.max((y + EXT) / CELL, 0), GN - 1.001), c = u | 0, r = v | 0, a = u - c, b = v - r, o = r * GN + c; return (H[o] * (1 - a) + H[o + 1] * a) * (1 - b) + (H[o + GN] * (1 - a) + H[o + GN + 1] * a) * b; };
  const onWalk = (x, y) => area === "city" && Math.abs(x) > 5 && Math.abs(y) > 5;
  const surface = (x, y) => terrainAt(x, y) + (onWalk(x, y) ? 0.15 : 0);

  // ---- shapes that are drawn and scanned
  const box = (m, x, y, z, hx, hy, hz, yaw = 0, o = false) => { (boxes[m] ??= []).push([x, y, z, hx, hy, hz, yaw]); statics.push(2, x, y, z, hx, hy, hz, yaw, 0, 0, 0); if (o) obst.push({ x, y, hx, hy, yaw }); };
  const cyl = (m, a, b, r0, r1 = r0, o = false) => { (cyls[m] ??= []).push([a, b, r0, r1]); statics.push(0, ...a, r0, ...b, r1, 0, 0); if (o) obst.push({ x: a[0], y: a[1], r: Math.max(r0, 0.05) }); };
  const ball = (m, x, y, z, a, b, c, o = false) => { (balls[m] ??= []).push([x, y, z, a, b, c]); statics.push(3, x, y, z, a, b, c, 0, 0, 0, 0); if (o) obst.push({ x, y, r: Math.max(a, b) }); };
  const add = (g, m, sh = true) => { const q = new THREE.Mesh(g, m); q.castShadow = sh; q.receiveShadow = true; group.add(q); dispose.push(g); return q; };
  const lampPost = (x, y, h = 4.6) => { const z = surface(x, y); cyl("metal", [x, y, z - 0.1], [x, y, z + 0.45], 0.1, 0.09, true); cyl("metal", [x, y, z + 0.4], [x, y, z + h], 0.055, 0.045); ball("lamp", x, y, z + h + 0.18, 0.2, 0.2, 0.22); cyl("metal", [x, y, z + h + 0.38], [x, y, z + h + 0.44], 0.24, 0.05); };
  const bench = (x, y, yaw) => { const z = surface(x, y), c = Math.cos(yaw), s = Math.sin(yaw); for (const k of [-0.1, 0.07, 0.24]) box("wood", x - s * k, y + c * k, z + 0.45, 0.85, 0.07, 0.025, yaw, k === 0.07); for (const k of [0.62, 0.8]) box("wood", x - s * 0.34, y + c * 0.34, z + k, 0.85, 0.025, 0.06, yaw); for (const k of [-0.7, 0.7]) box("metal", x + c * k - s * 0.1, y + s * k + c * 0.1, z + 0.22, 0.035, 0.22, 0.22, yaw); };
  const person = (x, y, m) => { const z = surface(x, y); for (const k of [-0.1, 0.1]) cyl("paint3", [x + k, y, z], [x + k * 0.8, y, z + 0.85], 0.07, 0.09, true); cyl(m, [x, y, z + 0.8], [x, y, z + 1.45], 0.17, 0.21); for (const k of [-1, 1]) cyl(m, [x + k * 0.24, y, z + 1.42], [x + k * 0.29, y + 0.06, z + 0.85], 0.055, 0.045); ball("skin", x, y, z + 1.65, 0.1, 0.12, 0.14); ball("darkwood", x, y - 0.02, z + 1.7, 0.11, 0.12, 0.12); };

  // ---- where trees may stand
  const free = [];
  const pathY = (x) => 5 * Math.sin(x * 0.11 + S1) - 3;
  const ring = (x, y) => Math.abs(Math.hypot(x / 20, (y + 1) / 17) - 1) * 18;
  const blocked = (x, y) => {
    if (area === "forest") return Math.abs(y - pathY(x)) < 1.7;
    if (area === "park") return ring(x, y) < 1.9 || Math.hypot((x + 15) / 8, (y - 14) / 5.5) < 1.25 || (Math.abs(x - 9) < 5.5 && Math.abs(y - 4) < 4.5) || Math.abs(x) < 1.6;
    return false;
  };
  const place = (x, y) => truth.every((t) => Math.hypot(t.x - x, t.y - y) > opt.spacing) && obst.every((o) => Math.hypot(o.x - x, o.y - y) > (o.r ?? Math.max(o.hx, o.hy)) + 0.9);

  // ---- site furniture
  if (area === "city") {
    for (const sx of [-1, 1]) for (const sy of [-1, 1]) {
      box("concrete", sx * (5 + 29.5), sy * (5 + 29.5), 0.0, 29.5, 29.5, 0.15);
      const plaza = sx > 0 && sy > 0;
      if (!plaza) for (const [u, v, w, d] of [[17, 17, 5.6, 5.6], [27.5, 16.5, 4.4, 5.1], [17, 27.5, 5.6, 4.4], [28, 27.5, 4, 4.4]]) {
        const h = R.r(8, 19), x = sx * u, y = sy * v, g = new THREE.BoxGeometry(2 * w, 2 * d, h), a = g.attributes.uv, n = g.attributes.normal;
        for (let i = 0; i < a.count; i++) { const side = Math.abs(n.getZ(i)) < 0.5; const wd = Math.abs(n.getX(i)) > 0.5 ? d : w; if (Math.abs(n.getX(i)) > 0.5) { const t = a.getX(i); a.setXY(i, a.getY(i) * 2 * wd / 6, (1 - t) * h / 6.4); } else a.setXY(i, side ? a.getX(i) * 2 * wd / 6 : 0.01, side ? a.getY(i) * h / 6.4 : 0.01); }
        const p = g.attributes.position; // brick courses run around the building, so use height for v
        for (let i = 0; i < a.count; i++) if (Math.abs(n.getZ(i)) < 0.5) a.setY(i, (p.getZ(i) + h / 2) / 6.4);
        for (let i = 0; i < a.count; i++) if (Math.abs(n.getX(i)) > 0.5) a.setX(i, (p.getY(i) + d) / 6);
        const m = add(g, facade((R() * 4) | 0)); m.position.set(x, y, 0.15 + h / 2);
        statics.push(2, x, y, 0.15 + h / 2, w, d, h / 2, 0, 0, 0, 0); obst.push({ x, y, hx: w, hy: d, yaw: 0 });
        box("white", x, y, h + 0.25, w + 0.22, d + 0.22, 0.2); box("concrete", x + w * 0.3, y - d * 0.2, h + 1.1, 1.1, 0.9, 0.7); box("darkwood", x, y, 3.35, w + 0.12, d + 0.12, 0.12);
        for (const k of [-0.5, 0.5]) { box(R.pick(["green", "red", "blue"]), x + k * w, sy * (v - d) - sy * 0.55, 2.85, w * 0.36, 0.6, 0.04); box(R.pick(["green", "red", "blue"]), sx * (u - w) - sx * 0.55, y + k * d, 2.85, 0.6, d * 0.36, 0.04); }
      }
      cyl("metal", [sx * 6, sy * 6, 0.1], [sx * 6, sy * 6, 5.2], 0.08, 0.07, true); cyl("metal", [sx * 6, sy * 6, 5.1], [sx * 2.4, sy * 6, 5.3], 0.05, 0.04); box("yellow", sx * 2.6, sy * 6, 4.85, 0.16, 0.14, 0.45); box("yellow", sx * 6, sy * 6 - sy * 0.18, 3.1, 0.13, 0.1, 0.36);
    }
    for (const s of [-1, 1]) for (const p of [12.5, 20.5, 28.5]) for (const q of [-1, 1]) { if (R() < 0.75) car(s * p, q * 3.9, 0); if (R() < 0.75) car(q * 3.9, s * p, Math.PI / 2); }
    for (const s of [-1, 1]) for (const p of [13, 25]) for (const q of [-1, 1]) { lampPost(s * p, q * 5.7, 5.6); lampPost(q * 5.7, s * p, 5.6); }
    for (const [x, y] of [[9.2, -6], [-6, 11], [-20, 6], [22, -5.9]]) { cyl("red", [x, y, 0.1], [x, y, 0.72], 0.12, 0.1, true); ball("red", x, y, 0.75, 0.13, 0.13, 0.12); cyl("red", [x - 0.2, y, 0.52], [x + 0.2, y, 0.52], 0.06); }
    for (const [x, y, yaw] of [[10.6, 12.5, 0], [18, 12.5, 0], [12, 24, 1.57], [26, 21, 1.57], [-18, 10.4, 0], [16, -10.4, 3.14]]) bench(x, y, yaw);
    for (const [px, py] of [[-1.7, 0], [1.7, 0], [-1.7, 1.3], [1.7, 1.3]]) cyl("metal", [-24 + px, 7 + py, 0.1], [-24 + px, 7 + py, 2.5], 0.05, 0.05, true); // bus shelter
    box("glass", -24, 7.65, 2.55, 2.1, 1.05, 0.05); box("glass", -24, 8.32, 1.35, 1.7, 0.02, 0.9); box("wood", -24, 8, 0.6, 1.3, 0.2, 0.03);
    for (const [x, y, m] of [[8, 9, "red"], [-9, -8.4, "blue"], [14, 15, "green"], [-14, 9.4, "yellow"], [21, 18.5, "blue"], [20, -9, "red"], [9, -20, "green"]]) person(x, y, m);
    for (let i = 0; i < 5; i++) cyl("concrete", [7.3 + i * 1.6, 10.2, 0.1], [7.3 + i * 1.6, 10.2, 0.95], 0.09, 0.08, true);
  }
  if (area === "park") {
    const z = Math.max(surface(6, 2), surface(12, 6), surface(6, 6), surface(12, 2)) + 0.05; // picnic pavilion: posts under one roof
    for (const x of [5.2, 9, 12.8]) for (const y of [1, 7]) cyl("darkwood", [x, y, z - 0.9], [x, y, z + 2.9], 0.12, 0.12, true);
    box("concrete", 9, 4, z - 0.35, 4.4, 3.6, 0.36); box("roof", 9, 4, z + 3.0, 4.9, 4.1, 0.09);
    for (const x of [7, 11]) { box("wood", x, 4, z + 0.76, 0.45, 1.1, 0.035, 0, true); for (const k of [-0.75, 0.75]) box("wood", x + k, 4, z + 0.45, 0.14, 1.1, 0.03); box("metal", x, 4, z + 0.38, 0.06, 0.8, 0.36); }
    for (let i = 0; i < 10; i++) { const a = i / 10 * 6.283 + 0.2, k = 1.14; lampPost(Math.cos(a) * 20 * k, -1 + Math.sin(a) * 17 * k, 4.2); if (i % 2) bench(Math.cos(a + 0.2) * 20 * 0.88, -1 + Math.sin(a + 0.2) * 17 * 0.88, a - Math.PI / 2 + 0.2); }
    for (const [x, y, m] of [[2.2, -8, "red"], [-2.4, 9, "blue"], [18, 9, "yellow"], [-19, -6, "green"], [7.8, 9.8, "blue"]]) person(x, y, m);
    cyl("metal", [3, -20, surface(3, -20)], [3, -20, surface(3, -20) + 2.2], 0.04, 0.04, true); box("green", 3, -20, surface(3, -20) + 1.9, 0.6, 0.03, 0.35);
  }
  if (area === "forest") {
    for (let i = 0; i < 16; i++) { const x = R.r(-30, 30), y = R.r(-30, 30), a = R.r(0.25, 0.9); if (Math.abs(y - pathY(x)) > 2) ball("rock", x, y, surface(x, y) + a * 0.12, a, a * R.r(0.6, 1), a * 0.6, true); }
    for (let i = 0; i < 7; i++) { const x = R.r(-26, 26), y = R.r(-28, 28), a = R() * 3.14, L = R.r(2, 4), r = R.r(0.12, 0.26), p = [x + Math.cos(a) * L, y + Math.sin(a) * L], q = [x - Math.cos(a) * L, y - Math.sin(a) * L]; if (Math.abs(y - pathY(x)) < 5) continue; cyl("barkoak", [...p, surface(...p) + r * 0.8], [...q, surface(...q) + r * 0.8], r, r * 0.7); obst.push({ x, y, hx: L, hy: r, yaw: a }); }
    for (let i = 0; i < 6; i++) { const x = R.r(-28, 28), y = R.r(-28, 28), r = R.r(0.16, 0.32); if (Math.abs(y - pathY(x)) > 2.2) { const z = surface(x, y); cyl("barkoak", [x, y, z - 0.2], [x, y, z + R.r(0.35, 0.8)], r * 1.15, r, true); } }
  }

  // ---- trees
  const names = Object.keys(A.mix).filter((k) => opt.species[k] !== false), pool = names.flatMap((k) => Array(A.mix[k]).fill(k));
  const variant = (k) => { // three shapes per species, reused at different sizes
    const seed = ((R() * 3) | 0) + 1, key = `${k}${seed}/${opt.foliage}`;
    let i = kinds.indexOf(key);
    if (i < 0) { i = kinds.length; kinds.push(key); variants.push(memo("tree" + key, () => growTree(k, seed * 97 + k.length * 13, opt.foliage))); }
    return i;
  };
  const plant = (x, y, k, real = true) => {
    const v = variant(k), t = variants[v], s = R.r(0.82, 1.16) * opt.size, yaw = R() * 6.283, z = surface(x, y), c = Math.cos(yaw) * s, q = Math.sin(yaw) * s;
    inst.push({ v, x, y, z, yaw, s, real });
    if (real) { // breast height is at 1.3 / s of the unscaled tree
      const h = 1.3 / s, [bx, by] = t.axisAt(h); // read from the drawn (and scanned) trunk itself
      truth.push({ x: x + bx * c - by * q, y: y + bx * q + by * c, z, dbh: 2 * t.radiusAt(h) * s, kind: k, height: t.H * s, crown: t.crown * s });
      obst.push({ x, y, r: t.D * s * 0.8 });
    }
  };
  if (pool.length) {
    if (area === "city") {
      const spots = [];
      for (const s of [-1, 1]) for (const q of [-1, 1]) for (const p of [9.5, 17, 21.5, 29]) { spots.push([s * p, q * 7]); spots.push([q * 7, s * p]); }
      for (let i = 0; i < 24; i++) spots.push([R.r(12, 30), R.r(14, 30)]);
      for (const [x, y] of spots) if (truth.length < opt.trees && place(x, y)) { plant(x, y, R.pick(pool)); if (Math.abs(x) < 8 || Math.abs(y) < 8) (boxes.soil ??= []).push([x, y, 0.13, 0.75, 0.75, 0.03, 0]); }
    } else for (let i = 0; i < 9000 && truth.length < opt.trees; i++) { const x = R.r(-30, 30), y = R.r(-30, 30); if (!blocked(x, y) && place(x, y)) plant(x, y, R.pick(pool)); }
    if (area !== "city") for (let i = 0; i < (area === "forest" ? 170 : 60); i++) { const a = R() * 6.283, d = R.r(HALF + 6, 60); const x = Math.max(-60, Math.min(60, Math.cos(a) * d * 1.25)), y = Math.max(-60, Math.min(60, Math.sin(a) * d * 1.25)); if (Math.max(Math.abs(x), Math.abs(y)) > HALF + 3) plant(x, y, R.pick(pool), false); }
  }
  // ---- shrubs: clutter for the detector, never counted as trees
  const nsh = Math.round(opt.shrubs), shrubV = [0, 1].map((i) => { const key = "shrub" + i; let j = kinds.indexOf(key); if (nsh && j < 0) { j = kinds.length; kinds.push(key); variants.push(memo(key, () => shrub(i + 5))); } return j; });
  for (let i = 0, n = 0; i < nsh * 30 && n < nsh; i++) {
    let x = R.r(-30, 30), y = R.r(-30, 30);
    if (area === "city") { x = R.r(11, 30); y = R.r(13, 30); }
    if (blocked(x, y) || obst.some((o) => Math.hypot(o.x - x, o.y - y) < (o.r ?? Math.max(o.hx, o.hy)) + 0.5)) continue;
    const s = R.r(0.6, 1.25); inst.push({ v: shrubV[n % 2], x, y, z: surface(x, y), yaw: R() * 6, s, real: false, shrub: true }); obst.push({ x, y, r: 0.55 * s }); n++;
  }

  // ---- draw everything
  const D = new THREE.Object3D(), up = V(0, 1, 0), imesh = (g, m, n, sh = true) => { const q = new THREE.InstancedMesh(g, m, n); q.castShadow = sh; q.receiveShadow = true; q.frustumCulled = false; group.add(q); return q; };
  const foliage = new THREE.Group(); group.add(foliage);
  variants.forEach((t, v) => {
    const list = inst.filter((i) => i.v === v), sp = SPECIES[t.kind] || { bark: "oak", card: "broad", col: "#617f3a" }, w = imesh(t.wood, bark(sp.bark), list.length), l = imesh(t.leaves, leafMaterial(sp.card, sp.col), list.length), c = new THREE.Color();
    list.forEach((i, k) => {
      D.position.set(i.x, i.y, i.z); D.rotation.set(0, 0, i.yaw); D.scale.setScalar(i.s); D.updateMatrix(); w.setMatrixAt(k, D.matrix); l.setMatrixAt(k, D.matrix);
      c.setHSL(0.24 + R.r(-0.035, 0.03), 0.25, 0.8).lerp(new THREE.Color(1, 1, 1), 0.45); if (opt.autumn) c.lerp(new THREE.Color().setHSL(R.r(0.02, 0.13), 0.9, 0.62), t.kind === "maple" || t.kind === "birch" ? opt.autumn : opt.autumn * 0.25);
      l.setColorAt(k, c);
    });
    foliage.add(l);
  });
  const ub = memo("ub", () => new THREE.BoxGeometry(2, 2, 2)), uc = memo("uc", () => new THREE.CylinderGeometry(1, 1, 1, 14)), us = memo("us", () => new THREE.IcosahedronGeometry(1, 2)), m3 = (k) => (k === "barkoak" ? bark("oak") : mat(k));
  D.rotation.set(0, 0, 0);
  for (const [k, a] of Object.entries(boxes)) { const q = imesh(ub, m3(k), a.length); a.forEach((b, i) => { D.position.set(b[0], b[1], b[2]); D.rotation.set(0, 0, b[6]); D.scale.set(b[3], b[4], b[5]); D.updateMatrix(); q.setMatrixAt(i, D.matrix); }); }
  for (const [k, a] of Object.entries(cyls)) { const q = imesh(uc, m3(k), a.length); a.forEach(([p, e, r0, r1], i) => { const d = V(...e).sub(V(...p)), L = d.length(); D.position.set((p[0] + e[0]) / 2, (p[1] + e[1]) / 2, (p[2] + e[2]) / 2); D.quaternion.setFromUnitVectors(up, d.normalize()); D.scale.set((r0 + r1) / 2, L, (r0 + r1) / 2); D.updateMatrix(); q.setMatrixAt(i, D.matrix); }); }
  for (const [k, a] of Object.entries(balls)) { const q = imesh(us, m3(k), a.length); a.forEach((b, i) => { D.position.set(b[0], b[1], b[2]); D.rotation.set(0, 0, 0); D.scale.set(b[3], b[4], b[5]); D.updateMatrix(); q.setMatrixAt(i, D.matrix); }); }

  const tg = new THREE.PlaneGeometry(2 * EXT, 2 * EXT, GN - 1, GN - 1), tp = tg.attributes.position;
  for (let i = 0; i < tp.count; i++) tp.setZ(i, terrainAt(tp.getX(i), tp.getY(i)));
  tg.computeVertexNormals();
  const px = 2048, sc = px / (2 * EXT), splat = canvasTex(px, px, (g, w) => {
    const X = (x) => (x + EXT) * sc, Y = (y) => (EXT - y) * sc, line = (f, wd, col) => { g.strokeStyle = col; g.lineWidth = wd * sc; g.lineJoin = "round"; g.beginPath(); f(); g.stroke(); };
    if (area === "city") {
      g.fillStyle = "#4b4c4d"; g.fillRect(0, 0, w, w);
      g.fillStyle = "#d9d6cb"; const st = (a, b, c, d) => g.fillRect(X(Math.min(a, c)), Y(Math.max(b, d)), Math.abs(c - a) * sc, Math.abs(d - b) * sc);
      for (let k = 8; k < EXT; k += 4) for (const s of [-1, 1]) { st(s * k, -0.07, s * (k + 2), 0.07); st(-0.07, s * k, 0.07, s * (k + 2)); }
      for (let k = -4.4; k < 4.6; k += 1.1) for (const s of [-1, 1]) { st(s * 5.6, k, s * 7.6, k + 0.55); st(k, s * 5.6, k + 0.55, s * 7.6); }
    } else {
      speckle(g, w, w, area === "forest" ? "#66543a" : "#6d8f42", area === "forest" ? ["#4e3f2a", "#7e6a48", "#5b6a35", "#8a7450", "#6f7f3e"] : ["#5f823a", "#7fa04e", "#86a357", "#5a7a35"], 5200, 3, area === "forest" ? 22 : 34, R);
      if (area === "forest") for (const [wd, c] of [[2.6, "#77654a"], [1.7, "#8d7a5b"]]) line(() => { for (let x = -EXT; x <= EXT; x++) g.lineTo(X(x), Y(pathY(x))); }, wd, c);
      else { for (const [wd, c] of [[3, "#a99f86"], [2.5, "#c9bea3"]]) { line(() => g.ellipse(X(0), Y(-1), 20 * sc, 17 * sc, 0, 0, 7), wd, c); line(() => { g.moveTo(X(0), Y(-EXT)); g.lineTo(X(0), Y(EXT)); }, wd * 0.9, c); } g.fillStyle = "#8c8160"; g.beginPath(); g.ellipse(X(-15), Y(14), 8.4 * sc, 5.9 * sc, 0, 0, 7); g.fill(); }
      g.globalAlpha = 0.33; for (const t of truth) { const q = g.createRadialGradient(X(t.x), Y(t.y), 2, X(t.x), Y(t.y), 2.4 * sc); q.addColorStop(0, "#3b2f1f"); q.addColorStop(1, "#3b2f1f00"); g.fillStyle = q; g.beginPath(); g.arc(X(t.x), Y(t.y), 2.4 * sc, 0, 7); g.fill(); } g.globalAlpha = 1;
    }
  });
  const detail = memo("detail" + area, () => canvasTex(512, 512, (g, w, h) => { speckle(g, w, h, "#808080", area === "city" ? ["#6a6a6a", "#969696"] : ["#4d4d4d", "#b4b4b4", "#979797"], area === "city" ? 5000 : 7000, 0.6, area === "forest" ? 6 : 2.6, rng(4), area === "park" ? 2.6 : 1); }, null, false));
  const gm = std({ map: splat, roughness: 1 });
  gm.onBeforeCompile = (s) => { s.uniforms.det = { value: detail }; s.fragmentShader = "uniform sampler2D det;\n" + s.fragmentShader.replace("#include <map_fragment>", "#include <map_fragment>\n diffuseColor.rgb *= mix(vec3(1.0), texture2D(det, vMapUv * 46.0).rgb * 2.0, 0.75) * mix(vec3(1.0), texture2D(det, vMapUv * 7.0).rgb * 2.0, 0.35);"); };
  add(tg, gm, false); dispose.push(splat, gm);
  const far = new THREE.Mesh(new THREE.RingGeometry(EXT * 0.99, 500, 4, 1, Math.PI / 4), std({ color: area === "forest" ? 0x59603a : area === "park" ? 0x6f8f49 : 0x77756e })); far.position.z = -0.3 - relief * 0.8; group.add(far); dispose.push(far.geometry, far.material);
  if (area === "park") { const w = add(new THREE.CircleGeometry(1, 48), memo("water", () => std({ color: 0x3f6b78, roughness: 0.06, metalness: 0.35, transparent: true, opacity: 0.88 })), false); w.scale.set(8.1, 5.6, 1); w.position.set(-15, 14, terrainAt(-15, 14) + 0.34); }
  // grass, ferns: drawn only (they lie below the slice the detector uses)
  if (area !== "city") {
    const n = Math.round((area === "park" ? 26000 : 15000) * Math.min(1, opt.grass)), q = imesh(memo("tuft", tuft), memo("tuftmat", () => new THREE.MeshLambertMaterial({ vertexColors: true, side: THREE.DoubleSide })), n, false), c = new THREE.Color();
    for (let i = 0; i < n; i++) { let x, y, k = 0; do { x = R.r(-38, 38); y = R.r(-38, 38); } while (blocked(x, y) && k++ < 20); const s = area === "park" ? R.r(0.45, 1) : R.r(0.8, 2.4); D.position.set(x, y, terrainAt(x, y) - 0.01); D.rotation.set(0, 0, R() * 6); D.scale.set(s, s, s * R.r(0.7, 1.3)); D.updateMatrix(); q.setMatrixAt(i, D.matrix); q.setColorAt(i, c.setHSL(R.r(0.2, 0.28), R.r(0.3, 0.5), area === "park" ? R.r(0.5, 0.72) : R.r(0.36, 0.6))); }
  }
  // canopy cover: share of the site under at least one crown
  let cov = 0; for (let x = -31; x < 32; x += 2) for (let y = -31; y < 32; y += 2) if (truth.some((t) => (t.x - x) ** 2 + (t.y - y) ** 2 < (t.crown * 0.88) ** 2)) cov++;
  const I = new Float32Array(inst.length * 7); inst.forEach((i, k) => I.set([i.v, i.x, i.y, i.z, i.yaw, i.s, 0], 7 * k));
  function car(x, y, yaw) { const p = "paint" + ((R() * 4) | 0), c = Math.cos(yaw), s = Math.sin(yaw), P = (u, v) => [x + u * c - v * s, y + u * s + v * c]; box(p, x, y, 0.62, 2.15, 0.88, 0.27, yaw, true); box(p, ...P(-0.15, 0), 0.92, 1.9, 0.84, 0.06, yaw); box("glass", ...P(-0.25, 0), 1.16, 1.18, 0.75, 0.2, yaw); box(p, ...P(-0.25, 0), 1.4, 1.05, 0.7, 0.045, yaw); for (const u of [-1.35, 1.35]) for (const v of [-0.8, 0.8]) cyl("rubber", [...P(u, v - 0.11), 0.33], [...P(u, v + 0.11), 0.33], 0.33); for (const v of [-0.6, 0.6]) { box("lamp", ...P(2.15, v), 0.68, 0.03, 0.18, 0.08, yaw); box("red", ...P(-2.15, v), 0.72, 0.03, 0.16, 0.08, yaw); } }
  return { area, group, foliage, truth, obst, surface, terrainAt, cover: cov / 1024, maxTree: Math.max(8, ...inst.map((i) => i.z + i.s * variants[i.v].H)), variants, msg: { type: "scene", variants: variants.map((v) => v.prims), statics: Float32Array.from(statics), instances: I, terrain: { h: H, n: GN, size: CELL, ext: EXT, half: HALF, max: hmax } }, free: () => dispose.forEach((d) => d.dispose()) };
}
function facade(i) {
  return memo("facade" + i, () => std({ map: canvasTex(512, 512, (g, w, h) => {
    const R = rng(i + 40), base = ["#8d4a37", "#c4b295", "#7b828a", "#a8644a"][i];
    speckle(g, w, h, base, ["#00000055", "#ffffff44"], 700, 1, 5, R, 0.5);
    if (i !== 2) { g.strokeStyle = "#0000002e"; for (let y = 0; y < h; y += 10) { g.beginPath(); g.moveTo(0, y); g.lineTo(w, y); g.stroke(); for (let x = (y / 10) % 2 ? 0 : 12; x < w; x += 24) { g.beginPath(); g.moveTo(x, y); g.lineTo(x, y + 10); g.stroke(); } } }
    for (let r = 0; r < 2; r++) for (let c = 0; c < 3; c++) { const x = 34 + c * 160, y = 60 + r * 256, W = 104, H = 146, q = g.createLinearGradient(x, y, x + W, y + H); g.fillStyle = "#e3ddcf"; g.fillRect(x - 9, y - 9, W + 18, H + 18); g.fillStyle = "#b5ad9b"; g.fillRect(x - 15, y + H + 7, W + 30, 10); q.addColorStop(0, "#8fa9b8"); q.addColorStop(0.5, "#33454f"); q.addColorStop(1, "#1f2b32"); g.fillStyle = q; g.fillRect(x, y, W, H); if (R() < 0.5) { g.fillStyle = "#d8cfb8bb"; g.fillRect(x, y, W, H * R.r(0.2, 0.6)); } g.fillStyle = "#e3ddcf"; g.fillRect(x + W / 2 - 3, y, 6, H); g.fillRect(x, y + H * 0.5 - 3, W, 6); }
  }), roughness: 0.85 }));
}
function shrub(seed) {
  const R = rng(seed * 31), tubes = [], leaves = [], prims = [], H = 1.5;
  for (let i = 0; i < 11; i++) { const a = R() * 6.283, l = R.r(0.8, 1.5), e = R.r(0.75, 1.35), pts = [V(0, 0, -0.05)]; for (let k = 1; k <= 3; k++) pts.push(V(Math.cos(a) * Math.cos(e) * l * k / 3, Math.sin(a) * Math.cos(e) * l * k / 3, Math.sin(e) * l * k / 3)); tubes.push({ pts, rad: [0.018, 0.014, 0.01, 0.005], sides: 4 }); for (let k = 0; k < 13; k++) { const p = pts[1 + (k % 3)].clone().add(V(R.r(-0.25, 0.25), R.r(-0.25, 0.25), R.r(-0.2, 0.2))); p.z = Math.max(0.15, p.z); leaves.push({ p, size: R.r(0.16, 0.28), n: V(R() - 0.5, R() - 0.5, R()).normalize(), a: R() * 6 }); } }
  for (const t of tubes) for (let k = 0; k < 3; k++) prims.push(0, ...t.pts[k].toArray(), t.rad[k], ...t.pts[k + 1].toArray(), t.rad[k + 1], 0, 0);
  for (const l of leaves) prims.push(1, ...l.p.toArray(), ...l.n.toArray(), l.size, 0.55, 0, 0);
  return { kind: "shrub", H, D: 0, crown: 0.8, at13: [0, 0], prims: Float32Array.from(prims), wood: woodGeometry(tubes), leaves: leafGeometry(leaves, V(0, 0, 0.4)) };
}
function tuft() {
  const R = rng(9), p = [], c = [], n = [], idx = [];
  for (let i = 0; i < 7; i++) { const a = R() * 6.283, b = R.r(0.03, 0.12), h = R.r(0.09, 0.2), w = 0.008, x = Math.cos(a) * b * 0.5, y = Math.sin(a) * b * 0.5, o = p.length / 3; p.push(x - Math.sin(a) * w, y + Math.cos(a) * w, 0, x + Math.sin(a) * w, y - Math.cos(a) * w, 0, x + Math.cos(a) * b, y + Math.sin(a) * b, h); c.push(0.35, 0.4, 0.25, 0.35, 0.4, 0.25, 1, 1, 0.8); n.push(0, 0, 1, 0, 0, 1, 0, 0, 1); idx.push(o, o + 1, o + 2); }
  const g = new THREE.BufferGeometry(); g.setAttribute("position", new THREE.Float32BufferAttribute(p, 3)); g.setAttribute("color", new THREE.Float32BufferAttribute(c, 3)); g.setAttribute("normal", new THREE.Float32BufferAttribute(n, 3)); g.setIndex(idx); return g;
}

// ---------------------------------------------------------------- vehicles
const part = (g, m, x = 0, y = 0, z = 0) => { const q = new THREE.Mesh(g, m); q.position.set(x, y, z); q.castShadow = q.receiveShadow = true; return q; };
export function buildRover(o) {
  const g = new THREE.Group(), paint = std({ color: o.colour, roughness: 0.38, metalness: 0.25 }), dark = mat("metal"), rub = mat("rubber"), L = o.length, W = o.width, r = o.wheel, z = r * 1.55 + 0.05, wheels = [];
  const hull = new THREE.Shape(), a = L / 2, h = 0.13; hull.moveTo(-a, -h); hull.lineTo(a * 0.86, -h); hull.lineTo(a, 0); hull.lineTo(a * 0.72, h); hull.lineTo(-a * 0.94, h); hull.lineTo(-a, h * 0.5); hull.closePath();
  const hg = new THREE.ExtrudeGeometry(hull, { depth: W * 0.62, bevelSize: 0.02, bevelThickness: 0.02, bevelSegments: 3 }); hg.rotateX(Math.PI / 2); hg.translate(0, W * 0.31, 0);
  g.add(part(hg, paint, 0, 0, z)); g.add(part(new THREE.BoxGeometry(L * 0.52, W * 0.46, 0.025), mat("glass"), -L * 0.12, 0, z + h + 0.03));
  for (const s of [-1, 1]) {
    g.add(part(new THREE.BoxGeometry(L * 0.86, 0.035, 0.05), dark, 0, s * W * 0.36, z - 0.05)); g.add(part(new THREE.SphereGeometry(0.03, 12, 8), mat("lamp"), a * 0.93, s * W * 0.2, z + 0.01)); g.add(part(new THREE.BoxGeometry(0.02, 0.09, 0.03), mat("red"), -a - 0.02, s * W * 0.2, z + 0.03));
    for (let i = 0; i < o.wheels / 2; i++) {
      const x = -a * 0.82 + i * (a * 1.64) / (o.wheels / 2 - 1), w = new THREE.Group(), t = part(new THREE.CylinderGeometry(r, r, 0.11, 26), rub), hub = part(new THREE.CylinderGeometry(r * 0.55, r * 0.55, 0.12, 6), paint);
      w.add(t, hub); for (let k = 0; k < 16; k++) { const b = part(new THREE.BoxGeometry(0.022, 0.115, 0.03), rub, Math.cos(k / 16 * 6.283) * r, 0, Math.sin(k / 16 * 6.283) * r); b.rotation.y = -k / 16 * 6.283; w.add(b); }
      w.position.set(x, s * W / 2, r); g.add(w); wheels.push(w);
      const arm = part(new THREE.CylinderGeometry(0.018, 0.022, z - r + 0.06, 8), dark, x * 0.93, s * W * 0.42, (z + r) / 2); arm.rotation.x = Math.PI / 2 - s * 0.35; g.add(arm);
    }
  }
  const top = Math.max(o.mast, z + 0.35), mast = part(new THREE.CylinderGeometry(0.022, 0.03, top - z - h, 14), dark, L * 0.12, 0, (top + z + h) / 2); mast.rotation.x = Math.PI / 2; g.add(mast);
  const head = new THREE.Group(), puck = part(new THREE.CylinderGeometry(0.075, 0.075, 0.1, 28), mat("rubber")); puck.rotation.x = Math.PI / 2; const band = part(new THREE.CylinderGeometry(0.077, 0.077, 0.045, 28), mat("glass")); band.rotation.x = Math.PI / 2; head.add(puck, band, part(new THREE.BoxGeometry(0.02, 0.03, 0.05), paint, 0.075, 0, 0)); head.position.set(L * 0.12, 0, top + 0.05); g.add(head);
  g.add(part(new THREE.BoxGeometry(0.05, 0.16, 0.05), dark, L * 0.16, 0, z + h + (top - z - h) * 0.55)); for (const s of [-1, 1]) { const e = part(new THREE.CylinderGeometry(0.017, 0.017, 0.02, 14), mat("glass"), L * 0.16 + 0.03, s * 0.05, z + h + (top - z - h) * 0.55); e.rotation.z = Math.PI / 2; g.add(e); }
  const ant = part(new THREE.CylinderGeometry(0.004, 0.006, 0.5, 6), dark, -a * 0.8, W * 0.22, z + 0.38); ant.rotation.x = Math.PI / 2; g.add(ant); const gps = part(new THREE.CylinderGeometry(0.06, 0.07, 0.035, 20), mat("white"), -a * 0.7, -W * 0.14, z + h + 0.06); gps.rotation.x = Math.PI / 2; g.add(gps);
  return { g, wheels, head, sensor: [L * 0.12, top + 0.05] };
}
export function buildDrone(o) {
  const g = new THREE.Group(), paint = std({ color: o.droneColour, roughness: 0.35, metalness: 0.2 }), dark = mat("metal"), rotors = [];
  const b = part(new THREE.SphereGeometry(0.26, 24, 14), paint); b.scale.set(1.25, 0.8, 0.45); g.add(b); const c = part(new THREE.SphereGeometry(0.2, 20, 12), mat("glass"), 0.08, 0, 0.05); c.scale.set(1.1, 0.75, 0.42); g.add(c);
  const pod = part(new THREE.CylinderGeometry(0.075, 0.085, 0.13, 20), mat("rubber"), 0.06, 0, -0.19); pod.rotation.x = Math.PI / 2; g.add(pod);
  for (let i = 0; i < 4; i++) {
    const a = Math.PI / 4 + i * Math.PI / 2, x = Math.cos(a) * 0.62, y = Math.sin(a) * 0.62, arm = part(new THREE.CylinderGeometry(0.018, 0.026, 0.6, 10), dark, x * 0.55, y * 0.55, 0.02); arm.rotation.z = a - Math.PI / 2; g.add(arm);
    const m = part(new THREE.CylinderGeometry(0.045, 0.045, 0.08, 16), paint, x, y, 0.05); m.rotation.x = Math.PI / 2; g.add(m);
    const r = new THREE.Group(); r.position.set(x, y, 0.11); r.add(part(new THREE.BoxGeometry(0.62, 0.035, 0.006), mat("rubber"))); const disc = new THREE.Mesh(new THREE.CircleGeometry(0.31, 28), memo("disc", () => new THREE.MeshBasicMaterial({ color: 0x9aa2a6, transparent: true, opacity: 0.2, side: THREE.DoubleSide, depthWrite: false }))); r.add(disc); g.add(r); rotors.push(r);
  }
  for (const s of [-1, 1]) { const k = part(new THREE.CylinderGeometry(0.01, 0.01, 0.5, 8), dark, 0, s * 0.23, -0.3); k.rotation.z = Math.PI / 2; g.add(k); for (const x of [-0.14, 0.14]) { const q = part(new THREE.CylinderGeometry(0.009, 0.009, 0.24, 6), dark, x, s * 0.19, -0.19); q.rotation.x = Math.PI / 2 + s * 0.32; g.add(q); } }
  g.scale.setScalar(o.droneSize);
  return { g, rotors };
}

// ---------------------------------------------------------------- route
export function planRover(world, o) {
  const G = 0.5, N = 2 * HALF / G, m = o.width / 2 + 0.25, block = new Uint8Array(N * N), xy = (i) => [(i % N + 0.5) * G - HALF, (((i / N) | 0) + 0.5) * G - HALF];
  for (let i = 0; i < N * N; i++) {
    const [x, y] = xy(i);
    if (Math.max(Math.abs(x), Math.abs(y)) > HALF - 1.2) { block[i] = 1; continue; }
    if (world.area === "park" && Math.hypot((x + 15) / 8.6, (y - 14) / 6.1) < 1) { block[i] = 1; continue; }
    for (const q of world.obst) {
      if (q.r !== undefined) { if ((q.x - x) ** 2 + (q.y - y) ** 2 < (q.r + m) ** 2) { block[i] = 1; break; } }
      else { const c = Math.cos(q.yaw), s = Math.sin(q.yaw), u = (x - q.x) * c + (y - q.y) * s, v = -(x - q.x) * s + (y - q.y) * c; if (Math.abs(u) < q.hx + m && Math.abs(v) < q.hy + m) { block[i] = 1; break; } }
    }
  }
  // keep only the largest connected open space
  const comp = new Int32Array(N * N).fill(-1); let best = -1, bs = 0;
  for (let s = 0, c = 0; s < N * N; s++) if (!block[s] && comp[s] < 0) { const st = [s]; comp[s] = c; let n = 0; while (st.length) { const i = st.pop(); n++; for (const j of [i - 1, i + 1, i - N, i + N]) if (j >= 0 && j < N * N && !block[j] && comp[j] < 0) { comp[j] = c; st.push(j); } } if (n > bs) { bs = n; best = c; } c++; }
  const near = (x, y) => { let b = -1, bd = 1e9; const cx = Math.floor((x + HALF) / G), cy = Math.floor((y + HALF) / G); for (let k = 0; k < 14; k++) { for (let r = cy - k; r <= cy + k; r++) for (let c = cx - k; c <= cx + k; c++) { if (Math.max(Math.abs(r - cy), Math.abs(c - cx)) !== k || r < 0 || c < 0 || r >= N || c >= N) continue; const i = r * N + c; if (comp[i] !== best) continue; const d = (r - cy) ** 2 + (c - cx) ** 2; if (d < bd) { bd = d; b = i; } } if (b >= 0) return b; } return -1; };
  const M = HALF - 3, wp = [], R = rng(o.seed + 5), s = o.rowSpacing;
  if (o.pattern === "rows") { let f = 1; for (let y = -M; y <= M + 0.01; y += s) { for (let x = -M; x <= M; x += 6) wp.push([x * f, y]); f = -f; } }
  else if (o.pattern === "spiral") for (let r = M; r > 1.5; r -= s / 4) for (let k = 0; k < 4; k++) wp.push([[-r, -r], [r, -r], [r, r], [-r, r - s]][k]);
  else if (o.pattern === "loop") for (let i = 0; i <= 48; i++) { const a = i / 48 * 6.283; wp.push([Math.cos(a) * M * 0.72, Math.sin(a) * M * 0.72]); }
  else for (let i = 0; i < 34; i++) wp.push([R.r(-M, M), R.r(-M, M)]);
  const cells = []; for (const [x, y] of wp) { const c = near(x, y); if (c >= 0 && c !== cells[cells.length - 1]) cells.push(c); }
  const path = [];
  for (let k = 0; k + 1 < cells.length; k++) { const p = astar(block, N, cells[k], cells[k + 1]); if (p) path.push(...(path.length ? p.slice(1) : p)); }
  let P = path.map(xy);
  const clear = (a, b) => { const n = Math.ceil(Math.hypot(a[0] - b[0], a[1] - b[1]) / 0.2); for (let i = 0; i <= n; i++) { const x = a[0] + (b[0] - a[0]) * i / n, y = a[1] + (b[1] - a[1]) * i / n; if (block[Math.floor((y + HALF) / G) * N + Math.floor((x + HALF) / G)]) return false; } return true; };
  for (let it = 0; it < 14; it++) for (let i = 1; i + 1 < P.length; i++) { const q = [(P[i - 1][0] + 2 * P[i][0] + P[i + 1][0]) / 4, (P[i - 1][1] + 2 * P[i][1] + P[i + 1][1]) / 4]; if (clear(P[i - 1], q) && clear(q, P[i + 1])) P[i] = q; }
  P = P.filter((p, i) => !i || Math.hypot(p[0] - P[i - 1][0], p[1] - P[i - 1][1]) > 0.02);
  return route(P);
}
function astar(block, N, a, b) {
  const g = new Float32Array(N * N).fill(Infinity), from = new Int32Array(N * N).fill(-1), heap = [], h = (i) => Math.hypot(i % N - b % N, ((i / N) | 0) - ((b / N) | 0));
  const push = (f, i) => { heap.push([f, i]); let c = heap.length - 1; while (c) { const p = (c - 1) >> 1; if (heap[p][0] <= heap[c][0]) break; [heap[p], heap[c]] = [heap[c], heap[p]]; c = p; } };
  const pop = () => { const t = heap[0], l = heap.pop(); if (heap.length) { heap[0] = l; let c = 0; for (;;) { let k = 2 * c + 1; if (k >= heap.length) break; if (k + 1 < heap.length && heap[k + 1][0] < heap[k][0]) k++; if (heap[k][0] >= heap[c][0]) break; [heap[k], heap[c]] = [heap[c], heap[k]]; c = k; } } return t[1]; };
  g[a] = 0; push(h(a), a);
  while (heap.length) {
    const i = pop(); if (i === b) { const p = [b]; while (p[p.length - 1] !== a) p.push(from[p[p.length - 1]]); return p.reverse(); }
    for (const [d, w] of [[1, 1], [-1, 1], [N, 1], [-N, 1], [N + 1, 1.414], [N - 1, 1.414], [-N + 1, 1.414], [-N - 1, 1.414]]) { const j = i + d; if (j < 0 || j >= N * N || block[j]) continue; if (w > 1 && (block[i + (Math.abs(d) - 1 === N || Math.abs(d) + 1 === N ? Math.sign(d) * N : 0)])) continue; const c = g[i] + w; if (c < g[j] - 1e-4) { g[j] = c; from[j] = i; push(c + h(j), j); } }
  }
  return null;
}
export function planDrone(o) {
  const M = HALF - 1, P = []; let f = 1;
  for (let y = -M; y <= M + 0.01; y += o.droneSpacing) { P.push([-M * f, y], [M * f, y]); f = -f; }
  return route(P);
}
function route(P) {
  const d = [0]; for (let i = 1; i < P.length; i++) d.push(d[i - 1] + Math.hypot(P[i][0] - P[i - 1][0], P[i][1] - P[i - 1][1]));
  const len = d[d.length - 1] || 0;
  return { P, len, at(s) { if (!P.length) return [0, 0]; s = Math.min(Math.max(s, 0), len); let lo = 0, hi = d.length - 1; while (hi - lo > 1) { const m = (lo + hi) >> 1; if (d[m] <= s) lo = m; else hi = m; } const f = hi === lo ? 0 : (s - d[lo]) / (d[hi] - d[lo] || 1); return [P[lo][0] + (P[hi][0] - P[lo][0]) * f, P[lo][1] + (P[hi][1] - P[lo][1]) * f]; } };
}
