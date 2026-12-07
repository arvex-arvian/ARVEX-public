// Runs web/face.js (the default "contour" face) in node with a fake canvas, a stub WebGL context and a
// fake clock, so the frame loop can be measured and checked without a browser (#1405).
//
//   node tests/face_harness.js check <web dir> <face parts...>   prints JSON for tests/test_face_frame_js.py
//   node tests/face_harness.js bench <web dir> <face parts...>   prints the JavaScript time per frame for each state
//
// <face parts...> are face.js's files in page order (web_parts("face.js") in tests/web_files.py, #1715).
//
// The bench times only the page's own JavaScript (building paths, moving particles, filling the WebGL
// buffer); the browser's rasterising and the graphics chip come on top, so it is a guide, not fps.
"use strict";
const path = require("path");
const { performance, PerformanceObserver } = require("perf_hooks");

const [mode, webDir, ...faceParts] = process.argv.slice(2);
const W = 1920, H = 1080;

// ---- fakes --------------------------------------------------------------------------------------
let recording = null;  // when set, every 2D call is pushed here as [name, args...]
const noop = () => {};
const gradient = { addColorStop: noop };
function fake2d() {
  const ctx = { canvas: null };
  for (const name of ["fillRect", "beginPath", "moveTo", "lineTo", "closePath", "fill", "stroke", "arc", "save",
    "restore", "translate", "scale", "setTransform", "quadraticCurveTo", "drawImage", "fillText", "setLineDash"]) {
    // Fixed arguments, not ...args: the fake itself mustn't allocate, or the bench counts its garbage.
    ctx[name] = (a, b, c, d, e, f) => { if (recording) recording.push([name, a, b, c, d, e, f]); };
  }
  ctx.createRadialGradient = () => gradient;
  ctx.createLinearGradient = () => gradient;
  ctx.measureText = () => ({ width: 120 });
  let dash = 0;
  Object.defineProperty(ctx, "lineDashOffset", {
    get: () => dash, set: (v) => { dash = v; if (recording) recording.push(["lineDashOffset", v]); },
  });
  return ctx;
}
function fakeGl() {
  // Every WebGL call is a no-op; constants are numbers, status checks pass.
  return new Proxy({}, {
    get: (_, key) => {
      if (key === "isContextLost") return () => false;
      if (key === "getShaderParameter" || key === "getProgramParameter") return () => true;
      if (typeof key === "string" && key === key.toUpperCase()) return 1;
      return () => ({});
    },
  });
}
function fakeCanvas(width = W, height = H) {
  const canvas = { clientWidth: width, clientHeight: height, width, height, addEventListener: noop };
  canvas.getContext = (type) => (type === "webgl" ? fakeGl() : (canvas._2d || (canvas._2d = fake2d())));
  return canvas;
}

let frames = [];
Object.assign(globalThis, {
  window: globalThis,
  innerWidth: W, innerHeight: H, devicePixelRatio: 1, screenX: 0, screenY: 0,
  location: { search: "" },
  document: { hidden: false, createElement: () => fakeCanvas(1, 1) },
  matchMedia: () => ({ matches: false }),
  addEventListener: noop, removeEventListener: noop,
  requestAnimationFrame: (cb) => { frames.push(cb); return frames.length; },
});
let clock = 0;  // ms, the fake frame clock; the face reads it as performance.now(), so every run is the same
Object.defineProperty(globalThis, "performance", { value: { now: () => clock }, configurable: true, writable: true });
require(path.join(webDir, "particles-gl.js"));
require(path.join(webDir, "trail.js"));
for (const part of faceParts) require(path.resolve(part));

/** One frame, `ms` after the last one. */
function tick(ms = 1000 / 60) {
  clock += ms;
  const due = frames;
  frames = [];
  for (const cb of due) cb(clock);
}
function run(face, seconds, each) {
  const n = Math.round(seconds * 60);
  for (let i = 0; i < n; i++) { if (each) each(i); tick(); }
}
// Voice levels like a real turn: a wobbling mic while listening, a wobbling voice while speaking.
const levels = (face) => (i) => {
  const t = i / 60, wobble = Math.abs(Math.sin(t * 9) * Math.sin(t * 2.3));
  face.setMicLevel(face.state === "listening" ? 0.25 + wobble * 0.5 : 0);
  face.setSpeechLevel(face.state === "speaking" ? 0.2 + wobble * 0.7 : 0);
};
const STATES = ["idle", "listening", "thinking", "speaking"];

// ---- check: deterministic facts for the tests -----------------------------------------------------
function check() {
  const out = {};
  const face = new window.ArvexFace(fakeCanvas());
  run(face, 6);            // past the swirl-in
  face.time += 600;        // ten minutes in, where a jump in a phase that is time × speed shows up most
  face.nextIdleRipple = face.time + 1.5;
  run(face, 1);
  const ctx = face.ctx;

  // The face lines' points, frame to frame, across every state change: the biggest move in pixels.
  const contourPoints = () => {
    recording = [];
    face.drawContours(face.time, 1);
    const pts = [];
    for (const call of recording) {
      if (call[0] === "stroke") break;  // the face lines come first, then the neck and chest
      if (call[0] === "lineTo" || call[0] === "moveTo") pts.push(call[1], call[2]);
    }
    recording = null;
    return pts;
  };
  const ringDashes = () => {
    recording = [];
    face.drawRings(face.time, 1);
    const d = recording.filter((c) => c[0] === "lineDashOffset").map((c) => c[1]);
    recording = null;
    return d;
  };
  const order = ["idle", "listening", "thinking", "speaking", "idle", "thinking", "idle"];
  const changeSteps = () => {
    const steps = { lines: [], rings: [], sameLength: true };  // past the intro the point count is fixed
    let prevPts = contourPoints(), prevRings = ringDashes();
    for (const state of order) {
      face.setState(state);
      face.setMicLevel(0); face.setSpeechLevel(0);  // the state change alone, no voice
      let lines = 0, rings = 0;
      for (let i = 0; i < 40; i++) {
        tick();
        const pts = contourPoints(), dashes = ringDashes();
        steps.sameLength = steps.sameLength && pts.length === prevPts.length && dashes.length === prevRings.length;
        for (let k = 0; k < pts.length; k++) lines = Math.max(lines, Math.abs(pts[k] - prevPts[k]));
        for (let k = 0; k < dashes.length; k++) rings = Math.max(rings, Math.abs(dashes[k] - prevRings[k]));
        prevPts = pts; prevRings = dashes;
      }
      steps.lines.push(+lines.toFixed(2));
      steps.rings.push(+rings.toFixed(2));
    }
    return steps;
  };
  const desk = changeSteps();
  out.stateChangeLineStep = desk.lines;  // px per frame, worst, for each change in `order`
  out.stateChangeRingStep = desk.rings;
  out.stateChangeSameLength = desk.sameLength;
  // The TV layout (#83) eases to its own state values, so it gets the same check.
  face.setLayout("tv");
  const tv = changeSteps();
  face.setLayout("desk");
  out.tvStateChangeLineStep = tv.lines;
  out.tvStateChangeRingStep = tv.rings;
  out.tvStateChangeSameLength = tv.sameLength;
  // The same in a steady state, for scale.
  face.setState("idle");
  run(face, 2);
  let steady = 0;
  let prevPts = contourPoints();
  for (let i = 0; i < 40; i++) {
    tick();
    const pts = contourPoints();
    for (let k = 0; k < pts.length; k++) steady = Math.max(steady, Math.abs(pts[k] - prevPts[k]));
    prevPts = pts;
  }
  out.steadyLineStep = +steady.toFixed(2);

  // The frame loop reuses its particles instead of making new ones.
  const before = face.spray.slice();
  run(face, 10);
  out.sprayReused = face.spray.every((s, i) => s === before[i]);
  out.sprayMoving = face.spray.some((s, i) => s.age < 1 && before[i] === s);
  // Sparks still come back to life in all three places (plume, sides of the head, shoulders).
  out.sprayAlive = face.spray.filter((s) => s.age <= s.life).length === face.spray.length;
  out.sprayPlume = face.spray.some((s) => s.y < -0.6);

  // The neck and chest lines are built once, not per frame: the same list a frame later.
  const strokes = face.bodyStrokes;
  recording = [];
  face.drawContours(face.time, 1);
  const a = recording.length;
  recording = null;
  tick();
  recording = [];
  face.drawContours(face.time, 1);
  out.bodyStrokesKept = Array.isArray(strokes) && strokes.length > 0 && face.bodyStrokes === strokes;
  out.bodySameCalls = recording.length === a;
  recording = null;
  out.ctxOk = !!ctx;

  // The side screens' scene and the 2D drawing (no WebGL) still draw their mountains.
  const drawn = (options) => {
    const f = new window.ArvexFace(fakeCanvas(), options);
    run(f, 8);
    recording = [];
    tick(200);  // past the side screens' frame gap
    const rects = recording.filter((c) => c[0] === "fillRect").length;
    recording = null;
    f.destroy();
    return rects;
  };
  out.sceneParticles = (() => { let n = 0; const add = window.ArvexPoints.prototype.add;
    window.ArvexPoints.prototype.add = function (...a) { n++; return add.apply(this, a); };
    drawn({ scene: true });
    window.ArvexPoints.prototype.add = add;
    return n; })();
  out.noGpuRects = drawn({ noGpu: true });
  console.log(JSON.stringify(out));
}

// ---- bench: JavaScript time per frame for each state ---------------------------------------------
async function bench() {
  const settle = () => new Promise((resolve) => setTimeout(resolve, 50));  // lets the gc entries arrive
  const seconds = Number(process.env.BENCH_SECONDS || 30);
  let gcCount = 0, gcMs = 0;
  const obs = new PerformanceObserver((list) => { for (const e of list.getEntries()) { gcCount++; gcMs += e.duration; } });
  obs.observe({ entryTypes: ["gc"] });
  const face = new window.ArvexFace(fakeCanvas());
  run(face, 8);
  const rows = [];
  for (const state of STATES) {
    face.setState(state);
    const each = levels(face);
    run(face, 3, each);  // warm up in this state
    await settle();
    const times = [];
    const gc0 = gcCount, gcMs0 = gcMs;
    const n = Math.round(seconds * 60);
    for (let i = 0; i < n; i++) {
      each(i);
      const t0 = performance.now();
      tick();
      times.push(performance.now() - t0);
    }
    await settle();
    times.sort((x, y) => x - y);
    const mean = times.reduce((s, x) => s + x, 0) / times.length;
    rows.push({ state, meanMs: +mean.toFixed(3), p99Ms: +times[Math.floor(times.length * 0.99)].toFixed(3),
      maxMs: +times[times.length - 1].toFixed(3), gc: gcCount - gc0, gcMs: +(gcMs - gcMs0).toFixed(1) });
  }
  obs.disconnect();
  console.log(JSON.stringify(rows));
}

// ---- profile: where the frame time goes, by function (self time) ---------------------------------
function profile() {
  const inspector = require("inspector");
  const session = new inspector.Session();
  session.connect();
  const face = new window.ArvexFace(fakeCanvas());
  run(face, 8);
  const allocations = (done) => {
    // Which functions allocate in the frame loop (sampled), as a share of the bytes.
    session.post("HeapProfiler.startSampling", { samplingInterval: 512,
      includeObjectsCollectedByMajorGC: true, includeObjectsCollectedByMinorGC: true }, () => {
      for (const state of STATES) { face.setState(state); run(face, 5, levels(face)); }
      session.post("HeapProfiler.stopSampling", (err, { profile: hp }) => {
        const bytes = new Map();
        const walk = (n) => {
          const f = n.callFrame, key = `${f.functionName || "(anon)"} ${path.basename(f.url)}:${f.lineNumber + 1}`;
          bytes.set(key, (bytes.get(key) || 0) + n.selfSize);
          n.children.forEach(walk);
        };
        walk(hp.head);
        const total = [...bytes.values()].reduce((s, x) => s + x, 0) || 1;
        done([{ allocKBPerFrame: +(total / 1024 / (5 * 60 * STATES.length)).toFixed(1) }].concat([...bytes]
          .sort((a, b) => b[1] - a[1]).slice(0, 10).map(([k, b]) => ({ alloc: k, pct: +((100 * b) / total).toFixed(1) }))));
      });
    });
  };
  session.post("Profiler.enable", () => session.post("Profiler.start", () => {
    for (const state of STATES) { face.setState(state); run(face, 10, levels(face)); }
    session.post("Profiler.stop", (err, { profile: p }) => allocations((alloc) => {
      const self = new Map(), byId = new Map(p.nodes.map((n) => [n.id, n]));
      const dt = p.timeDeltas;
      p.samples.forEach((id, i) => {
        const n = byId.get(id), f = n.callFrame;
        const key = `${f.functionName || "(anon)"} ${path.basename(f.url)}:${f.lineNumber + 1}`;
        self.set(key, (self.get(key) || 0) + (dt[i] || 0) / 1000);
      });
      const total = [...self.values()].reduce((s, x) => s + x, 0);
      const top = [...self].sort((a, b) => b[1] - a[1]).slice(0, 20)
        .map(([k, ms]) => ({ fn: k, pct: +((100 * ms) / total).toFixed(1) }));
      console.log(JSON.stringify(top.concat(alloc)));
    }));
  }));
}

if (mode === "check") check();
else if (mode === "bench") bench();
else if (mode === "profile") profile();
else { console.error("usage: node tests/face_harness.js check|bench|profile <web dir> <face parts...>"); process.exit(2); }
