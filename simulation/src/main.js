// Page: settings, simulation loop, drawing of points and results.
import * as THREE from "three";
import { OrbitControls } from "three/addons/controls/OrbitControls.js";
import { SPECIES } from "./trees.js";
import { AREAS, HALF, buildWorld, buildRover, buildDrone, planRover, planDrone, wind } from "./world.js";

const $ = (id) => document.getElementById(id);
const embedded = window.self !== window.top;
// ---------------------------------------------------------------- settings
// s: slider [min, max, step], u: unit, c: factor from setting to the detector's unit; w: what must be redone
const G = [
  ["Scene", "scene", [
    ["trees", "Number of trees", [5, 140, 1], 85], ["spacing", "Minimum spacing", [1.5, 9, 0.1], 2.8, "m"], ["size", "Tree size", [0.6, 1.3, 0.05], 1, "×"], ["foliage", "Leaf density", [0.2, 1.8, 0.1], 1, "×"], ["shrubs", "Shrubs", [0, 90, 1], 38],
    ["relief", "Hilliness", [0, 4, 0.1], 1.6], ["grass", "Grass and ferns", [0, 1, 0.1], 1], ["autumn", "Autumn colour", [0, 1, 0.05], 0], ["sun", "Sun height", [8, 80, 1], 48, "°"], ["seed", "Layout number", [1, 50, 1], 7]]],
  ["Rover", "rover", [
    ["useRover", "Use the rover", null, true], ["colour", "Body colour", "color", "#e8792b"], ["wheels", "Wheels", { 4: "4", 6: "6", 8: "8" }, "6"], ["length", "Length", [0.5, 1.8, 0.05], 0.95, "m"], ["width", "Width", [0.4, 1.2, 0.05], 0.7, "m"], ["wheel", "Wheel radius", [0.08, 0.3, 0.01], 0.15, "m"], ["mast", "Sensor height", [0.6, 3, 0.05], 1.45, "m"],
    ["speed", "Driving speed", [0.5, 5, 0.1], 2, "m/s"], ["pattern", "Route", { rows: "Rows", spiral: "Spiral inwards", loop: "One loop", random: "Random" }, "rows"], ["rowSpacing", "Row spacing", [4, 24, 0.5], 9, "m"]]],
  ["Rover scanner", "lidar", [
    ["rate", "Pulses per second", [5, 120, 1], 28, "k"], ["beams", "Beams", { 16: "16", 32: "32", 64: "64", 128: "128" }, "64"], ["fov", "Vertical field of view", [15, 110, 1], 60, "°"], ["tilt", "Tilt", [-30, 40, 1], 8, "°"], ["range", "Range", [8, 90, 1], 35, "m"], ["noise", "Range noise", [0, 6, 0.1], 0.8, "cm"], ["drift", "Position drift", [0, 15, 0.5], 1, "cm"], ["returns", "Returns per pulse", [1, 4, 1], 1]]],
  ["Drone", "drone", [
    ["useDrone", "Use the drone", null, true], ["droneColour", "Body colour", "color", "#e9e6dc"], ["droneSize", "Size", [0.5, 3, 0.1], 1.4, "×"], ["altitude", "Height above ground", [22, 90, 1], 36, "m"], ["droneSpeed", "Flying speed", [1, 15, 0.5], 4, "m/s"], ["droneSpacing", "Line spacing", [5, 30, 1], 11, "m"], ["droneRate", "Pulses per second", [2, 120, 1], 14, "k"], ["droneFov", "Swath angle", [20, 110, 1], 70, "°"], ["droneReturns", "Returns per pulse", [1, 5, 1], 3], ["droneNoise", "Range noise", [0, 8, 0.1], 1.5, "cm"]]],
];
const D = [ // detection settings: name in config/inventory.yaml, factor to its unit
  ["Find the ground", "ground", [["cloth_resolution", "Cloth resolution", [0.2, 2, 0.05], 0.5, "m"], ["class_threshold", "Ground class threshold", [0.05, 1.5, 0.05], 0.5, "m"], ["rigidness", "Cloth rigidness", [1, 3, 1], 3], ["refine_tolerance", "Refinement tolerance", [0.05, 0.6, 0.01], 0.15, "m"]]],
  ["Group points into trees", "segment", [["min_z", "Slice from", [0.3, 2, 0.1], 1, "m"], ["max_z", "Slice to", [2, 10, 0.1], 4, "m"], ["k", "Neighbours k", [10, 400, 5], 150], ["beta", "Density β", [0.05, 0.95, 0.05], 0.5], ["voxel_size", "Voxel size", [0.05, 0.4, 0.01], 0.15, "m"], ["min_tree_points", "Minimum points per tree", [10, 1000, 10], 50], ["lower_trunk_cores", "Cores on lower trunk only", null, false]]],
  ["Fit the trunk", "fit", [["breast_height", "Breast height", [0.8, 2, 0.01], 1.3, "m"], ["band_half_width", "Band half width", [0.05, 0.6, 0.01], 0.25, "m"], ["min_band_points", "Minimum band points", [10, 300, 5], 30], ["inlier_tolerance", "Inlier tolerance", [0.5, 8, 0.1], 2, "cm", 0.01], ["kernel_scale", "Outlier kernel", [0.5, 12, 0.1], 3, "cm", 0.01], ["ransac_iterations", "Circle guesses", [50, 6000, 50], 2000], ["min_radius", "Smallest radius", [1, 20, 0.5], 2.5, "cm", 0.01], ["max_radius", "Largest radius", [15, 150, 1], 75, "cm", 0.01], ["max_tilt_deg", "Maximum lean", [5, 45, 0.5], 22.5, "°"], ["split_stems", "Split merged stems", null, true], ["stem_gap", "Gap between stems", [2, 60, 1], 15, "cm", 0.01], ["trunk_ground_ring", "Breast height from ground around trunk", null, true], ["correct_ground_offset", "Correct larger ground steps", null, false], ["ground_check_tolerance", "Ground step allowed", [0, 1, 0.01], 0.5, "m"], ["complete_partial_stems", "Complete partly seen stems", null, false], ["full_height_taper", "Fit the whole slice (airborne)", null, false]]],
  ["Is it a trunk?", "fit", [["reject_non_stems", "Trunk checks", null, true], ["min_stem_dominance", "Points on the trunk surface", [0, 100, 1], 50, "%", 0.01], ["min_stem_continuity", "Continuous over height", [0, 100, 1], 80, "%", 0.01], ["max_interior_fraction", "Points allowed inside", [0, 100, 1], 20, "%", 0.01], ["min_surface_density", "Surface density", [0, 2000, 10], 600, "/m²"], ["sparse_trunk_min_dbh", "Sparse trunks pass from", [0, 100, 5], 30, "cm", 0.01], ["adaptive_surface_density", "Adapt density to distance", null, false], ["min_trunk_inlier_ratio", "Band points on the circle", [0, 100, 1], 20, "%", 0.01], ["min_fit_arc_coverage", "Circle seen, at least", [0, 60, 1], 25, "%", 0.01], ["min_top_above_breast_height", "Height above breast height", [0, 5, 0.1], 1, "m"], ["stem_check_top", "Check trunk up to", [1.8, 5, 0.1], 2.5, "m"], ["crown_slice_dominance", "Crown starts below", [0, 100, 1], 35, "%", 0.01], ["min_dbh", "Smallest DBH", [0, 50, 1], 0, "cm", 0.01], ["reject_posts", "Reject lamp and sign posts", null, true], ["post_max_dbh", "Posts are thinner than", [0, 40, 1], 20, "cm", 0.01], ["reject_walls", "Reject pieces of walls", null, true], ["follow_shaft", "Second look at rejected trunks", null, true], ["reject_roof_posts", "Reject posts under roofs", null, true], ["pole_action", "Bare poles", { flag: "Flag", reject: "Reject", off: "Ignore" }, "flag"], ["short_action", "Short, thick objects", { flag: "Flag", reject: "Reject", off: "Ignore" }, "flag"]]],
  ["Warnings and interval", "fit", [["confidence", "Confidence level", [50, 99, 1], 95, "%", 0.01], ["model_sd", "Systematic uncertainty", [0, 5, 0.1], 0.5, "cm", 0.01], ["ovality_sd", "Trunk ovality", [0, 15, 0.5], 3, "%", 0.01], ["dbh_offset", "DBH offset", [-2, 2, 0.1], 0, "cm", 0.01], ["min_arc_coverage", "Warn below circle seen", [0, 100, 1], 40, "%", 0.01], ["min_inlier_ratio", "Warn below band points on circle", [0, 100, 1], 30, "%", 0.01]]],
];
const PRESET = {
  default: ["Vehicle (default)", {}], backpack: ["Backpack", { complete_partial_stems: true, min_surface_density: 300 }],
  sparse: ["Sparse scan", { complete_partial_stems: true, min_surface_density: 150, adaptive_surface_density: true }], strict: ["Strict: fewer false trunks", { min_stem_dominance: 65, max_interior_fraction: 10, min_trunk_inlier_ratio: 35, min_dbh: 12, pole_action: "reject", short_action: "reject" }],
  air: ["Airborne, relaxed", { full_height_taper: true, min_surface_density: 40, reject_non_stems: false, max_tilt_deg: 30, max_radius: 90 }],
};
// The preset that did best on simulated scans of each area; "Optimize for environment" applies it.
const AREA_PRESET = { forest: "sparse", park: "default", city: "strict" };
const P = {}, DEF = {}, SPEC = {}, species = Object.fromEntries(Object.keys(SPECIES).map((k) => [k, true]));
for (const [, sec, rows] of [...G, ...D]) for (const r of rows) { const k = r[0]; P[k] = DEF[k] = r[3]; SPEC[k] = { sec, label: r[1], t: r[2], u: r[4] || "", f: r[5] || 1 }; }
const detKeys = D.flatMap((s) => s[2].map((r) => r[0]));
const detParams = () => { const o = { ground: {}, segment: {}, fit: {} }; for (const k of detKeys) { const s = SPEC[k]; o[s.sec][k] = typeof P[k] === "number" ? +(P[k] * s.f).toFixed(6) : P[k]; } o.fit.max_band_half_width = Math.max(0.75, o.fit.band_half_width); return o; };
let area = AREAS[location.hash.slice(1)] ? location.hash.slice(1) : "forest";
const setAreaDefaults = () => { const A = AREAS[area]; Object.assign(P, { trees: A.trees, spacing: A.spacing, relief: A.relief, shrubs: { forest: 38, park: 20, city: 10 }[area] }); for (const k of ["trees", "spacing", "relief", "shrubs"]) DEF[k] = P[k]; };
setAreaDefaults();

const store = { get() { try { return JSON.parse(localStorage.getItem("trunk-sim") || "{}"); } catch { return {}; } }, set() { try { const o = {}; for (const k in P) if (P[k] !== DEF[k] && !["trees", "spacing", "relief", "shrubs"].includes(k)) o[k] = P[k]; localStorage.setItem("trunk-sim", JSON.stringify(o)); } catch { /* private window */ } } };
for (const [k, v] of Object.entries(store.get())) if (k in P && typeof v === typeof P[k]) P[k] = v;

// ---------------------------------------------------------------- renderer
const renderer = new THREE.WebGLRenderer({ canvas: $("view"), antialias: true, powerPreference: "high-performance" });
renderer.setPixelRatio(Math.min(devicePixelRatio, 1.5)); renderer.shadowMap.enabled = true; renderer.shadowMap.type = THREE.PCFSoftShadowMap;
renderer.toneMapping = THREE.ACESFilmicToneMapping; renderer.toneMappingExposure = 1.05;
const scene = new THREE.Scene(), cam = new THREE.PerspectiveCamera(50, 1, 0.08, 900); cam.up.set(0, 0, 1); cam.position.set(-34, -44, 20);
const ctl = new OrbitControls(cam, renderer.domElement); ctl.enableDamping = true; ctl.maxPolarAngle = 1.555; ctl.target.set(0, 0, 3); ctl.maxDistance = 190;
const sun = new THREE.DirectionalLight(0xfff1d6, 3.1), hemi = new THREE.HemisphereLight(0xcfe3f5, 0x6d6a4a, 1.25); hemi.position.set(0, 0, 1);
sun.castShadow = true; sun.shadow.mapSize.set(4096, 4096); Object.assign(sun.shadow.camera, { left: -46, right: 46, top: 46, bottom: -46, near: 1, far: 240 }); sun.shadow.bias = -0.0006; sun.shadow.normalBias = 0.05; scene.add(sun, sun.target, hemi);
const sky = new THREE.Mesh(new THREE.SphereGeometry(600, 32, 20), new THREE.ShaderMaterial({ side: THREE.BackSide, depthWrite: false, fog: false, uniforms: { a: { value: new THREE.Color() }, b: { value: new THREE.Color() }, s: { value: new THREE.Vector3() } },
  vertexShader: "varying vec3 p; void main(){ p = normalize(position); gl_Position = projectionMatrix * modelViewMatrix * vec4(position,1.); }",
  fragmentShader: `varying vec3 p; uniform vec3 a,b,s; float h(vec2 q){return fract(sin(dot(q,vec2(127.1,311.7)))*43758.5);} float n(vec2 q){vec2 i=floor(q),f=fract(q);f=f*f*(3.-2.*f);return mix(mix(h(i),h(i+vec2(1,0)),f.x),mix(h(i+vec2(0,1)),h(i+vec2(1,1)),f.x),f.y);}
  void main(){ vec3 d=normalize(p); float z=max(d.z,0.); vec3 c=mix(b,a,pow(z,.55)); float k=max(dot(d,s),0.); c+=vec3(1.,.85,.6)*(pow(k,900.)*3.+pow(k,14.)*.22);
  if(d.z>.03){ vec2 q=d.xy/(d.z+.12)*1.6; float f=n(q)*.5+n(q*2.1)*.27+n(q*4.3)*.15+n(q*9.)*.08; c=mix(c,vec3(1.,.99,.97),smoothstep(.5,.78,f)*.75*smoothstep(.03,.25,d.z)); }
  gl_FragColor=vec4(c,1.);
  #include <colorspace_fragment>
  }` })); scene.add(sky);
function light() { const e = P.sun * Math.PI / 180, d = new THREE.Vector3(Math.cos(e) * -0.62, Math.cos(e) * -0.78, Math.sin(e)); sun.position.copy(d).multiplyScalar(110); const low = Math.max(0, 1 - P.sun / 35); sun.color.setHSL(0.1, 0.9, 0.94 - 0.24 * low); sun.intensity = 3.1 - 1.1 * low; const s = AREAS[area].sky; sky.material.uniforms.a.value.setHex(s[0]); sky.material.uniforms.b.value.setHex(s[1]).lerp(new THREE.Color(0xf4c48f), low * 0.7); sky.material.uniforms.s.value.copy(d); scene.fog = new THREE.FogExp2(sky.material.uniforms.b.value.clone(), AREAS[area].fog); }

// ---------------------------------------------------------------- point cloud
const CAP = 1600000, pg = new THREE.BufferGeometry(), pp = new Float32Array(3 * CAP), pk = new Float32Array(CAP);
pg.setAttribute("position", new THREE.BufferAttribute(pp, 3).setUsage(THREE.DynamicDrawUsage)); pg.setAttribute("kind", new THREE.BufferAttribute(pk, 1).setUsage(THREE.DynamicDrawUsage)); pg.setDrawRange(0, 0);
const pm = new THREE.ShaderMaterial({ transparent: true, uniforms: { size: { value: 1.6 }, zlo: { value: 0 }, zhi: { value: 18 }, alpha: { value: 0.75 }, big: { value: 3 } },
  vertexShader: "attribute float kind; uniform float size,zlo,zhi,big; varying vec3 c; vec3 ramp(float t){ vec3 a=vec3(.16,.30,.62),b=vec3(.10,.68,.66),d=vec3(.62,.83,.27),e=vec3(1.,.80,.22); return t<.33?mix(a,b,t*3.):t<.66?mix(b,d,(t-.33)*3.):mix(d,e,min(1.,(t-.66)*3.)); } void main(){ float t=clamp((position.z-zlo)/(zhi-zlo),0.,1.); c=kind>.5&&kind<1.5?ramp(t):kind>3.5?vec3(.55,.46,.36):mix(ramp(t),vec3(1.,.48,.17),kind<.5?.8:.15); vec4 m=modelViewMatrix*vec4(position,1.); gl_Position=projectionMatrix*m; gl_PointSize=clamp(size*26./-m.z,1.2,big); }",
  fragmentShader: "uniform float alpha; varying vec3 c; void main(){ gl_FragColor=vec4(c,alpha);\n#include <colorspace_fragment>\n }" });
const cloud = new THREE.Points(pg, pm); cloud.frustumCulled = false; scene.add(cloud);
let shown = 0, total = 0, thin = 1, seenPts = 0;
function addPoints(xyz, kind) {
  const n = kind.length; total += n;
  const a = shown;
  for (let i = 0; i < n; i++) { if (seenPts++ % thin) continue; if (shown >= CAP) { for (let j = 0; j < CAP / 2; j++) { pp[3 * j] = pp[6 * j]; pp[3 * j + 1] = pp[6 * j + 1]; pp[3 * j + 2] = pp[6 * j + 2]; pk[j] = pk[2 * j]; } shown = CAP / 2; thin *= 2; pg.attributes.position.clearUpdateRanges(); pg.attributes.kind.clearUpdateRanges(); pg.attributes.position.needsUpdate = pg.attributes.kind.needsUpdate = true; pg.setDrawRange(0, shown); return; } pp[3 * shown] = xyz[3 * i]; pp[3 * shown + 1] = xyz[3 * i + 1]; pp[3 * shown + 2] = xyz[3 * i + 2]; pk[shown++] = kind[i]; }
  pg.attributes.position.addUpdateRange(3 * a, 3 * (shown - a)); pg.attributes.kind.addUpdateRange(a, shown - a); pg.attributes.position.needsUpdate = pg.attributes.kind.needsUpdate = true; pg.setDrawRange(0, shown);
}
// after each GPU upload the ranges are done with
const clearRanges = () => { pg.attributes.position.clearUpdateRanges(); pg.attributes.kind.clearUpdateRanges(); };
const clusters = new THREE.Points(new THREE.BufferGeometry(), new THREE.PointsMaterial({ size: 0.045, vertexColors: true })); clusters.frustumCulled = false; scene.add(clusters);

// ---------------------------------------------------------------- workers
const url = (id) => URL.createObjectURL(new Blob([$(id).textContent], { type: "text/javascript" }));
const nW = Math.max(1, Math.min(4, (navigator.hardwareConcurrency || 4) - 2)), U = url("src-lidar"), scanners = Array.from({ length: nW }, () => new Worker(U)), detector = new Worker(url("src-detector"));
let epoch = 0, world = null, flight = 0, ready = 0, busy = false, wantDetect = false, finalDone = false, result = null, stageNow = "", sel = null, selPts = null, turn = 0; const lastHits = {};
for (const w of scanners) { w.onmessage = ({ data: m }) => { if (m.epoch !== epoch) return; if (m.type === "ready") { ready++; return; } flight--; if (m.kind.length) { const L = (lastHits[m.who] = []), st = Math.max(1, (m.kind.length / 44) | 0); for (let i = 0; i < m.kind.length && L.length < 44; i += st) L.push([m.xyz[3 * i], m.xyz[3 * i + 1], m.xyz[3 * i + 2]]); } addPoints(m.xyz, m.kind); count[m.who] += m.kind.length; window.sim.tap?.(m.xyz); if (total < 12e6) detector.postMessage({ type: "points", epoch, xyz: m.xyz }, [m.xyz.buffer]); }; w.onerror = (e) => say("Scanner error: " + e.message); }
detector.onerror = (e) => { busy = false; say("Detector error: " + e.message); };
detector.onmessage = ({ data: m }) => {
  if (m.type === "inspect") { if (sel && m.id === sel.id) { selPts = m.pts; drawSlice(); } return; }
  if (m.epoch !== epoch) return;
  if (m.type === "stage") { stageNow = m.stage; steps(); return; }
  busy = false; stageNow = "";
  if (m.type === "error") { if (m.final) { finalDone = true; hold = 14; } say(m.message); steps(); }
  else show(m);
  if (wantDetect) { wantDetect = false; detect(); }
};
function detect(final = done()) { if (!world || !total) return; if (busy) { wantDetect = true; return; } busy = true; detector.postMessage({ type: "detect", epoch, params: detParams(), final: final && flight === 0 }); }

// ---------------------------------------------------------------- simulation state
let rover, drone, pathR, pathD, rs = 0, ds = 0, t = 0, spin = 0, yaw = 0, dyaw = 0, roverZ = 0, playing = true, hold = 0, nextDetect = 5, err = [0, 0], count = { rover: 0, drone: 0 }, camMode = "follow", look = "world", beams;
const done = () => (!P.useRover || rs >= pathR.len) && (!P.useDrone || ds >= pathD.len);
const say = (s) => { if ($("msg").textContent !== s) $("msg").textContent = s; };
beams = new THREE.LineSegments(new THREE.BufferGeometry(), new THREE.LineBasicMaterial({ color: 0xff7a2b, transparent: true, opacity: 0.38, depthWrite: false })); beams.geometry.setAttribute("position", new THREE.BufferAttribute(new Float32Array(3 * 2 * 160), 3)); beams.frustumCulled = false; scene.add(beams);
const routeLine = new THREE.Line(new THREE.BufferGeometry(), new THREE.LineBasicMaterial({ color: 0xff7a2b, transparent: true, opacity: 0.6 })); routeLine.frustumCulled = false; scene.add(routeLine);
const marks = new THREE.Group(); scene.add(marks);

function rebuildRover() { if (rover) scene.remove(rover.g); rover = buildRover({ ...P, wheels: +P.wheels }); scene.add(rover.g); rover.g.visible = P.useRover; }
function rebuildDrone() { if (drone) scene.remove(drone.g); drone = buildDrone(P); scene.add(drone.g); drone.g.visible = P.useDrone; }
function plan() { pathR = planRover(world, P); pathD = planDrone(P); routeLine.geometry.dispose(); routeLine.geometry = new THREE.BufferGeometry().setFromPoints(pathR.P.map(([x, y]) => new THREE.Vector3(x, y, world.surface(x, y) + 0.05))); routeLine.visible = P.useRover; }
function restart() { // same scene, new scan
  epoch++; rs = ds = t = 0; hold = 0; nextDetect = 5; err = [0, 0]; count = { rover: 0, drone: 0 }; shown = total = seenPts = 0; thin = 1; pg.setDrawRange(0, 0); clearRanges(); flight = 0; ready = 0; busy = wantDetect = finalDone = false; result = null; sel = null; chosen = false; selPts = null; marks.clear(); clusters.geometry.setDrawRange(0, 0); roverZ = NaN;
  for (const w of scanners) w.postMessage({ ...world.msg, epoch });
  detector.postMessage({ type: "reset", epoch }); plan(); score(); drawSlice(); $("list").textContent = ""; $("why").textContent = "Select a tree to see how its trunk was found."; steps();
}
let building = 0;
function rebuild() { // new scene
  const id = ++building; $("load").hidden = false;
  setTimeout(() => {
    if (id !== building) return;
    if (world) { scene.remove(world.group); world.free(); }
    world = buildWorld(area, { ...P, species }); scene.add(world.group); light(); rebuildRover(); rebuildDrone(); applyLook(); restart(); $("load").hidden = true;
    pm.uniforms.zhi.value = Math.max(8, world.maxTree); setCam(camMode, true);
    for (const b of $("areas").children) b.setAttribute("aria-pressed", b.dataset.k === area);
  }, 40);
}
function goArea(k) { area = k; setAreaDefaults(); buildSetup(); try { history.replaceState(null, "", "#" + k); } catch { /* sandbox */ } rebuild(); }

const alt = () => Math.max(P.altitude, world.maxTree + 3);
function poseRover(s) { const [x, y] = pathR.at(s), [u, v] = pathR.at(s + 0.7); return { x, y, yaw: Math.hypot(u - x, v - y) > 0.05 ? Math.atan2(v - y, u - x) : yaw }; }
const turnTo = (a, b, f) => a + Math.atan2(Math.sin(b - a), Math.cos(b - a)) * f;
function step(dt) { // advance both vehicles by dt simulated seconds and queue their pulses
  t += dt; const e0 = [...err], k = Math.exp(-dt / 6), q = P.drift / 100 * Math.sqrt(1 - k * k), g = () => (Math.random() + Math.random() + Math.random() + Math.random() - 2) * 1.73; err = [err[0] * k + q * g(), err[1] * k + q * g()];
  const send = (m) => { flight++; scanners[turn++ % nW].postMessage({ type: "scan", epoch, ...m }); };
  if (P.useRover && rs < pathR.len) {
    const a = poseRover(rs), y0 = yaw; rs = Math.min(pathR.len, rs + P.speed * dt); const b = poseRover(rs); yaw = turnTo(yaw, b.yaw, Math.min(1, dt * 4));
    const sp0 = spin; spin += 2 * Math.PI * 10 * dt; const S = rover.sensor, z = (p) => world.surface(p.x, p.y) + S[1], at = (p, h) => ({ x: p.x + Math.cos(h) * S[0], y: p.y + Math.sin(h) * S[0], z: z(p) });
    send({ a: { ...at(a, y0), spin: sp0, ex: e0[0], ey: e0[1] }, b: { ...at(b, yaw), spin, ex: err[0], ey: err[1] }, rays: Math.max(1, Math.round(P.rate * 1000 * dt)), s: { kind: "rover", beams: +P.beams, fov: P.fov, tilt: P.tilt, range: P.range, noise: P.noise / 100, returns: P.returns } });
    for (const w of rover.wheels) w.rotation.y += P.speed * dt / P.wheel;
  }
  if (P.useDrone && ds < pathD.len) {
    const [x, y] = pathD.at(ds); ds = Math.min(pathD.len, ds + P.droneSpeed * dt); const [u, v] = pathD.at(ds), h = alt(), hd = Math.atan2(v - y, u - x); dyaw = turnTo(dyaw, hd, Math.min(1, dt * 2.5));
    const p = (X, Y) => ({ x: X, y: Y, z: world.terrainAt(0, 0) + h - 0.27 * P.droneSize, yaw: hd, ex: 0, ey: 0 });
    send({ a: p(x, y), b: p(u, v), rays: Math.max(1, Math.round(P.droneRate * 1000 * dt)), s: { kind: "drone", fov: P.droneFov, range: h + 40, noise: P.droneNoise / 100, returns: P.droneReturns } });
  }
}
function placeVehicles(dt) {
  const p = poseRover(rs), z = world.surface(p.x, p.y), c = Math.cos(yaw), s = Math.sin(yaw), L = P.length * 0.4, W = P.width * 0.5; roverZ = Number.isFinite(roverZ) ? roverZ + (z - roverZ) * Math.min(1, dt * 14) : z;
  const f = world.surface(p.x + c * L, p.y + s * L), b = world.surface(p.x - c * L, p.y - s * L), l = world.surface(p.x - s * W, p.y + c * W), r = world.surface(p.x + s * W, p.y - c * W);
  rover.g.position.set(p.x, p.y, roverZ); rover.g.rotation.set(0, 0, 0); rover.g.rotateZ(yaw); rover.g.rotateY(-Math.atan2(f - b, 2 * L)); rover.g.rotateX(Math.atan2(l - r, 2 * W)); rover.head.rotation.z = spin;
  const [x, y] = pathD.at(ds), k = P.useDrone && ds < pathD.len; drone.g.position.set(x, y, world.terrainAt(0, 0) + alt() + 0.12 * Math.sin(t * 1.3)); drone.g.rotation.set(0, 0, 0); drone.g.rotateZ(dyaw); drone.g.rotateY(k ? 0.09 : 0); if (playing) for (const [i, q] of drone.rotors.entries()) q.rotation.z += (i % 2 ? 1 : -1) * 1.3;
  const a = beams.geometry.attributes.position.array; let n = 0; const run = playing && !done();
  const fan = (o, L) => { for (const h of L || []) a.set([o.x, o.y, o.z, ...h], 6 * n++); };
  if (run && P.useRover && rs < pathR.len) fan(rover.head.getWorldPosition(new THREE.Vector3()), lastHits.rover);
  if (run && k) fan(drone.g.position, lastHits.drone);
  beams.geometry.setDrawRange(0, 2 * n); beams.geometry.attributes.position.needsUpdate = true;
}

// ---------------------------------------------------------------- results
const COL = { ok: 0x7fd06a, warning: 0xf5c542, failed: 0x9aa3a8, missed: 0xf0635a }, css = (k) => "#" + COL[k].toString(16).padStart(6, "0");
const tex = new Map();
function label(text, col) { const key = text + col; let q = tex.get(key); if (!q) { const c = document.createElement("canvas"); c.width = 256; c.height = 64; const g = c.getContext("2d"); g.font = "600 38px Bahnschrift,system-ui,sans-serif"; const w = g.measureText(text).width + 28; g.fillStyle = "#141a14dd"; g.beginPath(); g.roundRect(128 - w / 2, 4, w, 54, 12); g.fill(); g.fillStyle = col; g.textAlign = "center"; g.fillText(text, 128, 45); const x = new THREE.CanvasTexture(c); x.colorSpace = THREE.SRGBColorSpace; q = new THREE.SpriteMaterial({ map: x, depthTest: false, sizeAttenuation: false, transparent: true }); if (tex.size > 600) tex.clear(); tex.set(key, q); } const s = new THREE.Sprite(q); s.scale.set(0.1, 0.025, 1); s.renderOrder = 9; return s; }
const ringG = new THREE.TorusGeometry(1, 0.055, 8, 40), tubeG = new THREE.CylinderGeometry(1, 1, 1, 28, 1, true), mk = {}; for (const k in COL) { mk[k] = new THREE.MeshBasicMaterial({ color: COL[k], depthTest: false, transparent: true, opacity: 0.95 }); mk[k + "t"] = new THREE.MeshBasicMaterial({ color: COL[k], transparent: true, opacity: 0.3, side: THREE.DoubleSide, depthWrite: false }); }
function show(m) {
  result = m; finalDone = m.final; if (m.final) hold = 14;
  const T = world.truth, pairs = []; for (const t of T) t.hit = null; for (const r of m.records) r.truth = null;
  m.records.forEach((r) => { if (r.status !== "failed") T.forEach((t) => { const d = Math.hypot(t.x - r.x, t.y - r.y); if (d < 0.5) pairs.push([d, r, t]); }); });
  pairs.sort((a, b) => a[0] - b[0]); for (const [, r, t] of pairs) if (!r.truth && !t.hit) { r.truth = t; t.hit = r; }
  drawMarks(); const c = new Float32Array(m.slice.length), col = new THREE.Color();
  const pal = new Map(); for (let i = 0; i < m.labels.length; i++) { const l = m.labels[i]; let q = pal.get(l); if (!q) { col.setHSL((l * 0.61803) % 1, 0.75, 0.58); pal.set(l, (q = [col.r, col.g, col.b])); } c.set(q, 3 * i); m.slice[3 * i + 2] += world.surface(m.slice[3 * i], m.slice[3 * i + 1]); }
  clusters.geometry.dispose(); clusters.geometry = new THREE.BufferGeometry(); clusters.geometry.setAttribute("position", new THREE.BufferAttribute(m.slice, 3)); clusters.geometry.setAttribute("color", new THREE.BufferAttribute(c, 3));
  if (sel && !chosen && sel.status !== "ok") sel = null; // picked automatically: look for a better example
  if (sel) { const o = sel; sel = null; const n = m.records.filter((r) => Math.hypot(r.x - o.x, r.y - o.y) < 0.6).sort((a, b) => Math.hypot(a.x - o.x, a.y - o.y) - Math.hypot(b.x - o.x, b.y - o.y))[0]; if (n) pick(n, false); } 
  if (!sel) { const n = m.records.filter((r) => r.status === "ok").sort((a, b) => b.coverage - a.coverage)[0] || m.records[0]; if (n) pick(n, false); }
  score(); list(); steps();
}
function drawMarks() {
  marks.clear(); if (!result) return;
  for (const r of result.records) {
    const z = r.gz + P.breast_height, g = new THREE.Group(); g.position.set(r.x, r.y, z);
    if (r.status === "failed") { if (!showRej) continue; const s = label("×", css("failed")); g.add(s); marks.add(g); continue; }
    const rad = Math.max(r.radius, 0.04) + 0.03, ring = new THREE.Mesh(ringG, mk[r.status]); ring.scale.set(rad, rad, Math.max(rad, 0.25)); ring.renderOrder = 8; const tube = new THREE.Mesh(tubeG, mk[r.status + "t"]); tube.quaternion.setFromUnitVectors(new THREE.Vector3(0, 1, 0), new THREE.Vector3(r.a, r.b, 1).normalize()); tube.scale.set(rad, 3, rad); tube.position.set(r.a * 0.2, r.b * 0.2, 0.2);
    const s = label(`${(r.dbh * 100).toFixed(1)} cm${r.truth ? "" : " ?"}`, r.truth ? css(r.status) : css("missed")); s.position.set(0, 0, 1.05); g.add(ring, tube, s); marks.add(g);
  }
  if (result.final) for (const t of world.truth) if (!t.hit) { const s = label("missed", css("missed")), q = new THREE.Mesh(ringG, mk.missed); s.position.set(t.x, t.y, t.z + 2.3); q.position.set(t.x, t.y, t.z + 1.3); q.scale.setScalar(t.dbh / 2 + 0.06); q.renderOrder = 8; marks.add(s, q); }
}
function score() {
  const T = world ? world.truth : [], f = result ? result.records.filter((r) => r.status !== "failed") : [], m = f.filter((r) => r.truth), e = m.map((r) => (r.dbh - r.truth.dbh) * 100), n = e.length, rmse = n ? Math.sqrt(e.reduce((a, b) => a + b * b, 0) / n) : null, bias = n ? e.reduce((a, b) => a + b, 0) / n : null, ci = n ? m.filter((r) => r.lo <= r.truth.dbh && r.hi >= r.truth.dbh).length / n : null;
  const v = [[`${m.length}/${T.length}`, "trees found"], [f.length - m.length, "false trunks"], [result ? result.records.length - f.length : 0, "rejected"], [rmse === null ? "–" : rmse.toFixed(1) + " cm", "typical DBH error"], [bias === null ? "–" : (bias > 0 ? "+" : "") + bias.toFixed(1) + " cm", "average DBH bias"], [ci === null ? "–" : Math.round(ci * 100) + "%", `true DBH inside the ${P.confidence}% range`]];
  $("score").innerHTML = v.map(([a, b]) => `<div><b>${a}</b>${b}</div>`).join("");
}
let filt = "found", showRej = false;
function list() {
  if (!result) return; const F = result.records.filter((r) => (filt === "rejected" ? r.status === "failed" : r.status !== "failed" && (filt === "found" || !r.truth))), ul = $("list"); ul.textContent = "";
  F.sort((a, b) => (b.dbh || 0) - (a.dbh || 0) || b.nPoints - a.nPoints);
  for (const r of F.slice(0, 250)) { const li = document.createElement("li"), b = document.createElement("button"), i = document.createElement("i"), s = document.createElement("span"), sm = document.createElement("small"), o = document.createElement("span"); i.style.background = css(r.truth || r.status === "failed" ? r.status : "missed"); s.textContent = r.status === "failed" ? "Rejected group" : r.truth ? SPECIES[r.truth.kind].name : "Not a tree"; sm.textContent = r.message || "No warnings"; s.append(sm); o.textContent = r.dbh ? `${(r.dbh * 100).toFixed(1)} cm` : ""; b.append(i, s, o); b.className = sel === r ? "sel" : ""; b.onclick = () => pick(r, true); li.append(b); ul.append(li); }
  if (filt === "missed") { for (const t of world.truth.filter((t) => !t.hit)) { const li = document.createElement("li"), b = document.createElement("button"), i = document.createElement("i"), s = document.createElement("span"), o = document.createElement("span"); i.style.background = css("missed"); s.textContent = "Missed " + SPECIES[t.kind].name.toLowerCase(); o.textContent = `true ${(t.dbh * 100).toFixed(1)} cm`; b.append(i, s, o); b.onclick = () => { const n = result.records.filter((r) => r.status === "failed").sort((a, b) => Math.hypot(a.x - t.x, a.y - t.y) - Math.hypot(b.x - t.x, b.y - t.y))[0]; if (n && Math.hypot(n.x - t.x, n.y - t.y) < 1.5) pick(n, true); else fly(t.x, t.y, t.z); }; li.append(b); ul.append(li); } }
  for (const b of $("filter").children) { b.setAttribute("aria-pressed", b.dataset.k === filt); }
}
let chosen = false;
function pick(r, go) { sel = r; if (go) chosen = true; selPts = null; detector.postMessage({ type: "inspect", id: r.id }); $("why").textContent = r.status === "failed" ? "Rejected: " + r.message : `DBH ${(r.dbh * 100).toFixed(1)} cm, range ${(r.lo * 100).toFixed(1)}–${(r.hi * 100).toFixed(1)} cm.` + (r.truth ? ` True ${(r.truth.dbh * 100).toFixed(1)} cm.` : " There is no tree here.") + ` ${Math.round(r.coverage * 100)}% of the circle seen.` + (r.message ? " " + r.message + "." : ""); if (go) { fly(r.x, r.y, r.gz); list(); } drawSlice(); }
function fly(x, y, z) { setCam("free"); ctl.target.set(x, y, z + 1.4); const d = cam.position.clone().sub(ctl.target); d.z = 0; d.normalize().multiplyScalar(4.6); cam.position.set(x + d.x, y + d.y, z + 2.6); }
function drawSlice() { // left: side view; right: breast-height section with the fitted and true circles
  const c = $("slice"), g = c.getContext("2d"), W = c.width, H = c.height, r = sel; g.fillStyle = "#12160f"; g.fillRect(0, 0, W, H); if (!r || !selPts) return;
  const zmax = Math.max(4, P.max_z), sy = (H - 40) / zmax, X = (x) => 130 + x * sy, Y = (z) => H - 26 - z * sy, bh = P.breast_height, hw = P.band_half_width, sin = 0.0;
  g.fillStyle = "#ff7a2b3a"; g.fillRect(8, Y(bh + hw), 250, 2 * hw * sy); g.font = "22px Bahnschrift,system-ui,sans-serif"; g.fillStyle = "#b9beb1"; g.fillRect(8, Y(0), 250, 2);
  const rr = r.radius || 0.25, R = Math.max(0.32, rr * 1.9), k = (H - 60) / 2 / R, cx = 452, cy = H / 2 - 4; g.save(); g.beginPath(); g.rect(270, 0, W - 270, H); 
  g.fillStyle = "#cfd6c8"; for (let i = 0; i < selPts.length; i += 3) { const x = selPts[i], z = selPts[i + 2]; if (Math.abs(x) < 0.95) g.fillRect(X(x), Y(z), 1.7, 1.7); } g.clip();
  for (let i = 0; i < selPts.length; i += 3) { if (Math.abs(selPts[i + 2] - bh) > hw) continue; const d = r.radius ? Math.abs(Math.hypot(selPts[i], selPts[i + 1]) - rr) : 9; g.fillStyle = d < P.inlier_tolerance / 100 * 1.4 ? "#ff9a57" : "#87908a"; g.fillRect(cx + selPts[i] * k, cy - selPts[i + 1] * k, 2.6, 2.6); }
  if (r.truth) { g.strokeStyle = "#ffffff"; g.setLineDash([7, 6]); g.lineWidth = 2; g.beginPath(); g.arc(cx + (r.truth.x - r.x) * k, cy - (r.truth.y - r.y) * k, r.truth.dbh / 2 * k, 0, 7); g.stroke(); g.setLineDash([]); }
  if (r.radius) { g.strokeStyle = css(r.truth ? r.status : "missed"); g.lineWidth = 3; g.beginPath(); g.arc(cx, cy, rr * k, 0, 7); g.stroke(); } g.restore();
  if (r.radius) { g.strokeStyle = css(r.truth ? r.status : "missed"); g.lineWidth = 2; for (const s of [-1, 1]) { g.beginPath(); g.moveTo(X(s * rr + r.a * (P.min_z - bh)), Y(P.min_z)); g.lineTo(X(s * rr + r.a * (Math.min(r.top || 2.5, zmax) - bh)), Y(Math.min(r.top || 2.5, zmax))); g.stroke(); } }
  g.fillStyle = "#b9beb1"; g.fillText("side", 10, 24); g.fillText(`${bh.toFixed(2)} m`, 180, Y(bh) + 8); g.fillText(r.truth ? "from above, dashed = true" : "from above", 280, 24); g.fillText(`${Math.round(R * 100)} cm`, W - 82, H - 10); g.fillRect(W - 90 - R * k, H - 18, R * k, 3);
}
function steps() { const L = [...$("steps").children], i = { ground: 1, segment: 2, fit: 3 }[stageNow]; L.forEach((l, j) => { l.className = finalDone && !busy ? "done" : busy && i ? (j < i ? "done" : j === i || (i === 3 && j === 4) ? "on" : "") : j === 0 ? "on" : result ? "done" : ""; }); }

// ---------------------------------------------------------------- cameras and looks
function setCam(m, snap) { camMode = m; for (const b of $("cams").children) b.setAttribute("aria-pressed", b.dataset.k === m); ctl.enabled = m !== "eye"; cam.fov = m === "eye" ? 72 : 50; cam.updateProjectionMatrix(); if (rover) rover.g.traverse((o) => { if (o.isMesh) o.layers.set(0); }); if (!world) return;
  if (m === "follow") { const p = pathR && P.useRover ? pathR.at(rs) : [0, 0], z = world.surface(...p); last = null; if (snap || cam.position.distanceTo(new THREE.Vector3(p[0], p[1], z)) > 16) cam.position.set(p[0] - 5.6, p[1] - 5.2, z + 3.1); ctl.target.set(p[0], p[1], z + 1.1); if (snap) clearView(1); }
  if (m === "drone") { const [x, y] = pathD.at(ds), z = alt(); last = null; ctl.target.set(x, y, z - 1); cam.position.set(x - 9, y - 10, z + 5.5); }
  if (m === "top") { ctl.target.set(0, 0, 0); cam.position.set(0, -34, 82); } }
let last = null;
const sees = (ax, ay, bx, by) => world.obst.every((o) => { const big = o.r === undefined; if (big && Math.min(o.hx, o.hy) < 2.5) return true; const n = 14; for (let i = 2; i <= n; i++) { const x = ax + (bx - ax) * i / n, y = ay + (by - ay) * i / n; if (big ? Math.abs(x - o.x) < o.hx + 2.3 && Math.abs(y - o.y) < o.hy + 2.3 : (x - o.x) ** 2 + (y - o.y) ** 2 < (o.r + 0.4) ** 2) return false; } return true; });
function clearView(f) { // swing the camera around the rover when a trunk or a wall gets in between
  const T = ctl.target, dx = cam.position.x - T.x, dy = cam.position.y - T.y, d = Math.hypot(dx, dy), a = Math.atan2(dy, dx); if (sees(T.x, T.y, cam.position.x, cam.position.y)) return;
  for (const q of [1, 0.6, 0.35]) for (let i = 1; i <= 24; i++) { const w = a + (i % 2 ? 1 : -1) * ((i + 1) >> 1) * 0.262, e = d * q; if (sees(T.x, T.y, T.x + Math.cos(w) * e, T.y + Math.sin(w) * e)) { const v = a + (w - a) * f, g = d + (e - d) * f; cam.position.x = T.x + Math.cos(v) * g; cam.position.y = T.y + Math.sin(v) * g; return; } }
}
function moveCam() { if (camMode === "follow" || camMode === "drone") { const o = (camMode === "follow" ? rover : drone).g.position; if (last) { const d = o.clone().sub(last); ctl.target.add(d); cam.position.add(d); } last = o.clone(); if (camMode === "follow") clearView(0.07); const gz = world.surface(cam.position.x, cam.position.y) + 0.35; if (cam.position.z < gz) cam.position.z = gz; } else last = null;
  if (camMode === "eye") { const h = rover.head.getWorldPosition(new THREE.Vector3()); cam.position.set(h.x + Math.cos(yaw) * 0.16, h.y + Math.sin(yaw) * 0.16, h.z + 0.12); cam.lookAt(h.x + Math.cos(yaw) * 10, h.y + Math.sin(yaw) * 10, h.z - 0.4); } else ctl.update(); }
function applyLook() { if (!world) return; world.group.visible = look !== "points" && look !== "groups"; world.foliage.visible = look === "world"; cloud.visible = look !== "groups"; pm.uniforms.alpha.value = look === "world" ? 0.5 : 0.9; pm.uniforms.big.value = look === "world" ? 2.6 : 5; pm.uniforms.size.value = look === "world" ? 1.1 : 1.8; clusters.visible = look === "groups"; sky.visible = look === "world" || look === "trunks"; scene.background = sky.visible ? null : new THREE.Color(0x10150f); for (const b of $("looks").children) b.setAttribute("aria-pressed", b.dataset.k === look); }

// ---------------------------------------------------------------- controls
const fmt = (k) => { const s = SPEC[k], v = P[k]; if (typeof v !== "number") return ""; const d = Array.isArray(s.t) && s.t[2] < 0.1 ? 2 : Array.isArray(s.t) && s.t[2] < 1 ? 1 : 0; return v.toFixed(d) + (s.u ? (s.u.length < 2 || s.u[0] === "/" ? "" : " ") + s.u : ""); };
let timer = 0;
const later = (f, ms) => { clearTimeout(timer); timer = setTimeout(f, ms); };
function changed(k) {
  store.set(); const s = SPEC[k].sec; if (detKeys.includes(k)) { if (hold) stopTour(); later(() => { detect(); drawMarks(); }, 350); return; }
  if (k === "sun") return light();
  if (s === "scene") return later(rebuild, 500);
  if (["useRover", "useDrone", "pattern", "rowSpacing", "droneSpacing"].includes(k)) { rebuildRover(); rebuildDrone(); return later(restart, 400); }
  if (s === "rover" && k !== "speed") { rebuildRover(); if (k === "mast" || k === "width") later(restart, 500); } else if (["droneColour", "droneSize"].includes(k)) rebuildDrone(); else if (finalDone || done()) later(restart, 500);
}
function stopTour() { if ($("tour").checked) { $("tour").checked = false; say("Tour stopped so you can tune this scan. Tick “Tour all areas” to continue."); } }
function control(k) {
  const s = SPEC[k], l = document.createElement("label"), n = document.createElement("span"), o = document.createElement("output"); l.className = "ctl" + (P[k] !== DEF[k] ? " mod" : ""); n.textContent = s.label; if (detKeys.includes(k)) l.title = `${s.sec}.${k}`; let i;
  if (Array.isArray(s.t)) { i = document.createElement("input"); i.type = "range"; [i.min, i.max, i.step] = s.t; i.value = P[k]; o.textContent = fmt(k); l.append(n, o, i); }
  else if (s.t && typeof s.t === "object") { i = document.createElement("select"); for (const [v, x] of Object.entries(s.t)) i.add(new Option(x, v)); i.value = P[k]; l.append(n, i); }
  else { i = document.createElement("input"); i.type = s.t === "color" ? "color" : "checkbox"; if (s.t) i.value = P[k]; else i.checked = P[k]; l.append(n, i); }
  i.id = "c-" + k; i.addEventListener(s.t === "color" ? "change" : "input", () => { P[k] = Array.isArray(s.t) ? +i.value : i.type === "checkbox" ? i.checked : i.value; if (k === "max_z" || k === "min_z") P.max_z = Math.max(P.max_z, P.min_z + 1); o.textContent = fmt(k); l.classList.toggle("mod", P[k] !== DEF[k]); changed(k); });
  return l;
}
const btn = (text, f) => { const b = document.createElement("button"); b.textContent = text; b.onclick = f; return b; };
function yaml() { const d = detParams(), out = ["# From simulation/index.html. Use with: fip inventory cloud.laz -c this_file.yaml"]; for (const s of ["ground", "segment", "fit"]) { const L = detKeys.filter((k) => SPEC[k].sec === s && P[k] !== DEF[k]).map((k) => `  ${k}: ${d[s][k]}`); if (s === "fit" && d.fit.max_band_half_width !== 0.75) L.push(`  max_band_half_width: ${d.fit.max_band_half_width}`); if (L.length) out.push(s + ":", ...L); } return out.length > 1 ? out.join("\n") + "\n" : out[0] + "\n# All detection settings are at their defaults.\n{}\n"; }
// A profile file is what the main program saves: only settings that differ from its defaults, in its
// units. Breast height, confidence and calibration belong to the organisation, not to a site.
const NOT_IN_PROFILE = ["breast_height", "confidence", "model_sd", "dbh_offset"];
let profName = "", profMsg = "";
const NICE = { forest: "forest", park: "park", city: "city" };
function profileDoc(name) {
  const d = detParams(), doc = { name, summary: "", saved: new Date().toISOString().slice(0, 10), source: "simulation", ground: {}, segment: {}, fit: {} };
  for (const k of detKeys) if (P[k] !== DEF[k] && !NOT_IN_PROFILE.includes(k)) doc[SPEC[k].sec][k] = d[SPEC[k].sec][k];
  const m = result && finalDone ? result.records.filter((r) => r.truth && r.status !== "failed").length : 0;
  doc.summary = `Tuned in the rover simulation (${NICE[area]}${m ? `: ${m} of ${world.truth.length} trees found, ${result.records.filter((r) => !r.truth && r.status !== "failed").length} false trunks` : ""}).`;
  return doc;
}
function exportProfile() {
  const name = (profName || `Simulation ${NICE[area]}`).trim(), doc = profileDoc(name), text = JSON.stringify(doc, null, 1), n = ["ground", "segment", "fit"].reduce((a, s) => a + Object.keys(doc[s]).length, 0), left = NOT_IN_PROFILE.filter((k) => P[k] !== DEF[k]).map((k) => SPEC[k].label.toLowerCase());
  profMsg = `Saved ${n} changed setting${n === 1 ? "" : "s"}. In the main program, open “Import a profile” in the sidebar.` + (left.length ? ` Not included, set there yourself: ${left.join(", ")}.` : "");
  const a = document.createElement("a"); a.href = URL.createObjectURL(new Blob([text], { type: "application/json" })); a.download = name.toLowerCase().replace(/[^a-z0-9]+/g, "-").replace(/^-|-$/g, "") + ".json"; a.click(); setTimeout(() => URL.revokeObjectURL(a.href), 5000);
  $("profMsg").textContent = profMsg; return text;
}
function importProfile(text) {
  let doc; try { doc = JSON.parse(text); } catch { doc = null; }
  if (!doc || typeof doc !== "object" || !["ground", "segment", "fit"].some((s) => doc[s] && typeof doc[s] === "object")) { profMsg = "This is not a settings profile."; $("profMsg").textContent = profMsg; return; }
  for (const k of detKeys) if (!NOT_IN_PROFILE.includes(k)) P[k] = DEF[k];
  const skipped = []; let n = 0;
  for (const s of ["ground", "segment", "fit"]) for (const [k, v] of Object.entries(doc[s] || {})) {
    const q = SPEC[k], val = typeof v === "number" && q ? +(v / q.f).toFixed(4) : v;
    if (!q || q.sec !== s || typeof val !== typeof DEF[k] || (Array.isArray(q.t) && (val < q.t[0] || val > q.t[1])) || (q.t && !Array.isArray(q.t) && !(val in q.t))) { if (k !== "max_band_half_width") skipped.push(k); continue; }
    P[k] = val; n++;
  }
  profName = String(doc.name || ""); profMsg = `Loaded ${n} setting${n === 1 ? "" : "s"}.` + (skipped.length ? ` Not available here: ${skipped.join(", ")}.` : "");
  store.set(); buildSetup(); if (hold) stopTour(); detect(); drawMarks();
}
function profileBox() {
  const d = document.createElement("div"), h = document.createElement("h2"), p = document.createElement("p"), n = document.createElement("input"), r = document.createElement("div"), f = document.createElement("input"), m = document.createElement("p");
  h.textContent = "Settings profile"; p.textContent = "Save the detection settings for this environment, then import the file in the main program."; n.type = "text"; n.id = "profName"; n.setAttribute("aria-label", "Profile name"); n.placeholder = `Simulation ${NICE[area]}`; n.value = profName; n.maxLength = 60; n.oninput = () => (profName = n.value);
  f.type = "file"; f.id = "profFile"; f.accept = ".json,application/json"; f.hidden = true; f.onchange = async () => { if (f.files[0]) importProfile(await f.files[0].text()); };
  m.id = "profMsg"; m.setAttribute("role", "status"); m.textContent = profMsg; r.className = "row"; if (!embedded) r.append(btn("Export profile", exportProfile)); r.append(btn("Import profile", () => f.click()), f); p.className = "note"; m.className = "note"; d.append(h, p, n, r, m); return d;
}
function usePreset(q) { for (const k of detKeys) P[k] = PRESET[q][1][k] ?? DEF[k]; store.set(); buildSetup(); detect(); }
function buildSetup() {
  const el = $("setup"), open = new Set([...el.querySelectorAll("details[open]")].map((d) => d.dataset.k)); if (!open.size && !el.children.length) open.add("Fit the trunk"); el.textContent = "";
  const sec = (title, node) => { const d = document.createElement("details"), s = document.createElement("summary"); d.dataset.k = title; d.open = open.has(title); s.textContent = title; d.append(s, node); return d; }, body = (rows) => { const b = document.createElement("div"); for (const r of rows) b.append(control(r[0])); return b; };
  const h = document.createElement("h2"); h.textContent = "Detection"; const p = document.createElement("p"); p.textContent = "Same settings as your program. Changes apply to the current scan right away; orange means changed."; el.append(h, p);
  const pr = document.createElement("label"); pr.className = "ctl"; pr.append("Preset"); const ps = document.createElement("select"); ps.id = "preset"; ps.add(new Option("Custom", "")); for (const [k, v] of Object.entries(PRESET)) ps.add(new Option(v[0], k)); ps.value = Object.keys(PRESET).find((q) => detKeys.every((k) => P[k] === (PRESET[q][1][k] ?? DEF[k]))) || ""; ps.onchange = () => { if (!ps.value) return; if (hold) stopTour(); usePreset(ps.value); }; pr.append(ps); el.append(pr);
  for (const [t, , rows] of D) el.append(sec(t, body(rows)));
  const r = document.createElement("div"); r.className = "row"; r.append(btn("Optimize for environment", () => { const q = AREA_PRESET[area]; $("tour").checked = false; usePreset(q); }), btn("Reset detection", () => { for (const k of detKeys) P[k] = DEF[k]; store.set(); buildSetup(); detect(); }), btn("Copy as YAML", async (e) => { const b = e.target; try { await navigator.clipboard.writeText(yaml()); b.textContent = "Copied"; } catch { b.textContent = "Copy blocked"; } setTimeout(() => (b.textContent = "Copy as YAML"), 1600); })); if (!embedded) r.append(btn("Save point cloud", savePly)); el.append(r);
  const best = document.createElement("p"); best.id = "best"; best.textContent = `Best preset for this area: ${PRESET[AREA_PRESET[area]][0]}.`; el.append(best);
  el.append(profileBox());
  const h2 = document.createElement("h2"); h2.textContent = "World and vehicles"; el.append(h2);
  for (const [t, k, rows] of G) { const b = body(rows); if (k === "scene") for (const [q, s] of Object.entries(SPECIES)) if (AREAS[area].mix[q]) { const l = document.createElement("label"), i = document.createElement("input"); l.className = "ctl"; i.type = "checkbox"; i.id = "sp-" + q; i.checked = species[q]; i.oninput = () => { species[q] = i.checked; later(rebuild, 500); }; l.append(s.name, i); b.append(l); } el.append(sec(t, b)); }
  const r2 = document.createElement("div"); r2.className = "row"; r2.append(btn("Reset world and vehicles", () => { for (const [, , rows] of G) for (const q of rows) P[q[0]] = DEF[q[0]]; for (const k in species) species[k] = true; store.set(); buildSetup(); rebuild(); })); el.append(r2);
}
function savePly() { const n = shown, head = new TextEncoder().encode(`ply\nformat binary_little_endian 1.0\nelement vertex ${n}\nproperty float x\nproperty float y\nproperty float z\nend_header\n`), a = document.createElement("a"); a.href = URL.createObjectURL(new Blob([head, pp.slice(0, 3 * n)])); a.download = `simulated_${area}.ply`; a.click(); setTimeout(() => URL.revokeObjectURL(a.href), 5000); }
const seg = (id, items, cur, f) => { for (const [k, v] of items) { const b = btn(v, () => f(k)); b.dataset.k = k; b.setAttribute("aria-pressed", k === cur); $(id).append(b); } };
seg("areas", Object.entries(AREAS).map(([k, a]) => [k, a.name]), area, goArea);
seg("cams", [["follow", "Follow rover"], ["eye", "Rover eye"], ["drone", "Drone"], ["top", "Overview"], ["free", "Free"]], camMode, (k) => setCam(k, true));
seg("looks", [["world", "World"], ["trunks", "No leaves"], ["points", "Points"], ["groups", "Groups"]], look, (k) => { look = k; applyLook(); });
seg("filter", [["found", "Found"], ["missed", "Wrong or missed"], ["rejected", "Rejected"]], filt, (k) => { filt = k; showRej = k === "rejected"; drawMarks(); list(); });
$("play").onclick = () => { playing = !playing; $("play").textContent = playing ? "Pause" : "Play"; $("play").setAttribute("aria-pressed", playing); };
$("restart").onclick = () => restart(); $("speed").oninput = () => ($("speedOut").textContent = $("speed").value + "×");
for (const [b, a] of [["tSetup", "setup"], ["tResults", "results"]]) $(b).onclick = () => { $(a).hidden = !$(a).hidden; if (innerWidth <= 820 && !$(a).hidden) { const o = a === "setup" ? "results" : "setup"; $(o).hidden = true; $(o === "setup" ? "tSetup" : "tResults").setAttribute("aria-pressed", false); } $(b).setAttribute("aria-pressed", !$(a).hidden); };
if (innerWidth <= 820) for (const [b, a] of [["tSetup", "setup"], ["tResults", "results"]]) { $(a).hidden = true; $(b).setAttribute("aria-pressed", false); }
addEventListener("keydown", (e) => { if (e.code === "Space" && !/INPUT|SELECT|BUTTON|SUMMARY/.test(e.target.tagName)) { e.preventDefault(); $("play").click(); } });

// ---------------------------------------------------------------- frame loop
const size = () => { renderer.setSize(innerWidth, innerHeight, false); cam.aspect = innerWidth / innerHeight; const l = innerWidth > 820 && !$("setup").hidden ? 324 : 0, r = innerWidth > 820 && !$("results").hidden ? 348 : 0; cam.setViewOffset(innerWidth, innerHeight, (r - l) / 2, 0, innerWidth, innerHeight); cam.updateProjectionMatrix(); };
addEventListener("resize", size); size();
let prev = performance.now(); const still = matchMedia("(prefers-reduced-motion: reduce)");
function frame(now) {
  requestAnimationFrame(frame); const dt = Math.min(0.05, (now - prev) / 1000); prev = now; if (!world || !pathR) return;
  if (!still.matches) wind.value += dt;
  if (playing && ready === nW && $("load").hidden) {
    if (!done()) { let left = dt * +$("speed").value; while (left > 1e-4 && flight < nW * 2) { const d = Math.min(0.06, left); step(d); left -= d; if (done()) break; } if (t > nextDetect && !busy && total > 20000) { nextDetect = t + 12; detect(false); } }
    else if (!finalDone) { if (!busy && flight === 0) detect(true); }
    else if ($("tour").checked && hold > 0) { hold -= dt; if (hold <= 0) { const k = Object.keys(AREAS); goArea(k[(k.indexOf(area) + 1) % k.length]); } }
  }
  placeVehicles(dt || 0.016); moveCam();
  const f = Math.min(P.useRover ? rs / (pathR.len || 1) : 1, P.useDrone ? ds / (pathD.len || 1) : 1); $("bar").firstChild.style.width = f * 100 + "%";
  if (!(finalDone && !$("tour").checked)) say(!done() ? `Scanning ${AREAS[area].name.toLowerCase()}: ${(total / 1e6).toFixed(2)} million points, canopy cover ${Math.round(world.cover * 100)}%` : !finalDone ? "Scan complete. Finding the trunks…" : `Finished in ${(result ? result.time.total / 1000 : 0).toFixed(1)} s of computing. Next area in ${Math.ceil(hold)} s`);
  else if (result && !busy && $("msg").textContent.startsWith("Scan complete")) say(`Finished. ${(total / 1e6).toFixed(2)} million points.`);
  renderer.render(scene, cam); clearRanges();
}
window.sim = { P, get world() { return world; }, get cam() { return cam; }, get result() { return result; }, get state() { return { total, rs, len: pathR?.len, ds, dlen: pathD?.len, finalDone, busy, flight, ready, count, tris: renderer.info.render.triangles, t }; }, goArea, setCam, detect, restart, detParams, yaml, profileDoc, exportProfile, importProfile, cloud: () => pp.slice(0, 3 * shown), set look(k) { look = k; applyLook(); }, fly };
buildSetup(); score(); rebuild(); requestAnimationFrame(frame);
