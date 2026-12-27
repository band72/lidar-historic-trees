// Scans one area with the page's own world and scanner, without a browser. Appended by
// `build.py --export-cloud` to three.js, trees.js, world.js and lidar.js; run with Node.js.
// process.argv: main.js (for the default settings), options as JSON, output prefix.
{
  const fs = require("fs"), [, mainJs, optText, out] = process.argv.slice(1);
  const opt = JSON.parse(optText);
  // the default settings are the page's: the table G at the top of main.js
  const table = fs.readFileSync(mainJs, "utf8").match(/const G = (\[[\s\S]*?\n\]);/);
  if (!table) throw new Error("the settings table G was not found in main.js");
  const P = Object.fromEntries(eval(table[1]).flatMap((s) => s[2].map((r) => [r[0], r[3]])));
  const unknown = Object.keys(opt.settings).filter((k) => !(k in P));
  if (unknown.length) throw new Error("unknown setting: " + unknown);
  const A = AREAS[opt.area];
  Object.assign(P, { trees: A.trees, spacing: A.spacing, relief: A.relief, shrubs: { forest: 38, park: 20, city: 10 }[opt.area] }, opt.settings);
  Math.random = rng(P.seed * 7919 + 1); // the same file every time
  // textures are painted on canvases that nobody looks at here
  const pen = () => new Proxy({}, { get: (o, k) => (k in o ? o[k] : () => pen()), set: (o, k, v) => ((o[k] = v), true) });
  globalThis.document = { createElement: () => ({ getContext: pen, style: {} }) };
  const world = buildWorld(opt.area, { ...P, species: Object.fromEntries(Object.keys(SPECIES).map((k) => [k, true])) });
  LIDAR.setScene(world.msg);
  const fd = fs.openSync(out + ".f32", "w"), DT = 0.02;
  let n = 0;
  const sweep = (m) => { const r = LIDAR.scan(m); n += r.kind.length; fs.writeSync(fd, new Uint8Array(r.xyz.buffer, r.xyz.byteOffset, r.xyz.byteLength)); };
  const turnTo = (a, b, f) => a + Math.atan2(Math.sin(b - a), Math.cos(b - a)) * f;
  if (P.useRover) { // as step() in main.js
    const path = planRover(world, P), S = buildRover({ ...P, wheels: +P.wheels }).sensor;
    let s = 0, yaw = 0, spin = 0, err = [0, 0];
    const pose = (d) => { const [x, y] = path.at(d), [u, v] = path.at(d + 0.7); return { x, y, yaw: Math.hypot(u - x, v - y) > 0.05 ? Math.atan2(v - y, u - x) : yaw }; };
    const at = (p, h) => ({ x: p.x + Math.cos(h) * S[0], y: p.y + Math.sin(h) * S[0], z: world.surface(p.x, p.y) + S[1] });
    const k = Math.exp(-DT / 6), q = P.drift / 100 * Math.sqrt(1 - k * k), g = () => (Math.random() + Math.random() + Math.random() + Math.random() - 2) * 1.73;
    while (s < path.len) {
      const e0 = err, y0 = yaw, sp0 = spin, a = pose(s);
      err = [err[0] * k + q * g(), err[1] * k + q * g()];
      s = Math.min(path.len, s + P.speed * DT);
      const b = pose(s);
      yaw = turnTo(yaw, b.yaw, Math.min(1, DT * 4)); spin += 2 * Math.PI * 10 * DT;
      sweep({ a: { ...at(a, y0), spin: sp0, ex: e0[0], ey: e0[1] }, b: { ...at(b, yaw), spin, ex: err[0], ey: err[1] }, rays: Math.max(1, Math.round(P.rate * 1000 * DT)), s: { kind: "rover", beams: +P.beams, fov: P.fov, tilt: P.tilt, range: P.range, noise: P.noise / 100, returns: P.returns } });
    }
  }
  if (P.useDrone) {
    const path = planDrone(P), h = Math.max(P.altitude, world.maxTree + 3), z = world.terrainAt(0, 0) + h - 0.27 * P.droneSize;
    for (let d = 0; d < path.len;) {
      const [x, y] = path.at(d); d = Math.min(path.len, d + P.droneSpeed * DT);
      const [u, v] = path.at(d), yaw = Math.atan2(v - y, u - x);
      sweep({ a: { x, y, z, yaw, ex: 0, ey: 0 }, b: { x: u, y: v, z, yaw, ex: 0, ey: 0 }, rays: Math.max(1, Math.round(P.droneRate * 1000 * DT)), s: { kind: "drone", fov: P.droneFov, range: h + 40, noise: P.droneNoise / 100, returns: P.droneReturns } });
    }
  }
  fs.closeSync(fd);
  fs.writeFileSync(out + ".json", JSON.stringify({ points: n, truth: world.truth.map((t) => ({ x: t.x, y: t.y, z: t.z, dbh: t.dbh, kind: t.kind })) }));
}
