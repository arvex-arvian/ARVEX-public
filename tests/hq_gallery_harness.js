// Runs HQ's GALLERY tab (#2013) in node with a small fake page and prints what it does, as JSON.
// Used by tests/test_hq_gallery.py; usage: node hq_gallery_harness.js <dashboard/hq folder>
// The photos are made-up sizes: no real image, no browser, no network.
"use strict";
const fs = require("fs");
const vm = require("vm");
const { hqFiles } = require("./hq_files.js");

const byId = {}, winOn = {}, docOn = {}, draws = [];
let rafQ = [], blobs = { made: 0, revoked: 0 }, closed = 0, imgOk = false;
function el(tag, id) {
  const e = { tagName: String(tag).toUpperCase(), id, className: "", style: {}, dataset: {}, hidden: false, textContent: "",
    children: [], parent: null, on: {}, clicks: 0, width: 0, height: 0,
    get classList() { const s = this, has = c => s.className.split(" ").includes(c);
      return { contains: has, add(c) { if (!has(c)) s.className = (s.className + " " + c).trim(); },
        remove(c) { s.className = s.className.split(" ").filter(x => x !== c).join(" "); } }; },
    appendChild(c) { if (c.parent) c.remove(); c.parent = this; this.children.push(c); return c; },
    remove() { if (this.parent) { this.parent.children = this.parent.children.filter(x => x !== this); this.parent = null; } },
    querySelector(sel) { for (const c of this.children) {
      if (sel.startsWith(".") ? c.className.split(" ").includes(sel.slice(1)) : c.tagName === sel.toUpperCase()) return c;
      const d = c.querySelector(sel); if (d) return d; } return null; },
    addEventListener(t, f) { (this.on[t] = this.on[t] || []).push(f); }, setPointerCapture() {}, click() { this.clicks++; },
    getContext() { return { drawImage: (src, x, y, w, h) => draws.push([w, h]) }; } };
  if (id === "gal-dir") e.webkitdirectory = false;
  return e;
}
const document = { getElementById: id => byId[id] || (byId[id] = el("div", id)), createElement: t => el(t, null),
  addEventListener(t, f) { (docOn[t] = docOn[t] || []).push(f); }, hidden: false };
const reduced = { matches: false };
class FakeImage { set src(u) { this.u = u; } decode() { if (!imgOk) return Promise.reject(new Error("EncodingError"));
  this.naturalWidth = 1200; this.naturalHeight = 800; return Promise.resolve(); } }
const ctx = vm.createContext({ HQ_NO_START: true, console, Date, Number, Math, Set, Map, Object, Array, String, JSON, Promise, RegExp,
  document, navigator: { userAgent: "Mozilla/5.0 Chrome/131", maxTouchPoints: 0 }, innerWidth: 1280, innerHeight: 800,
  matchMedia: q => (q.includes("reduced-motion") ? reduced : { matches: false }),
  addEventListener(t, f) { (winOn[t] = winOn[t] || []).push(f); }, setTimeout: () => 0, clearTimeout() {},
  requestAnimationFrame: f => { rafQ.push(f); return rafQ.length; }, cancelAnimationFrame() { rafQ = []; },
  createImageBitmap: f => (f.px ? Promise.resolve({ width: f.px[0], height: f.px[1], close() { closed++; } }) : Promise.reject(new Error("InvalidStateError"))),
  URL: { createObjectURL: () => { blobs.made++; return "blob:x"; }, revokeObjectURL: () => { blobs.revoked++; } }, Image: FakeImage });
ctx.globalThis = ctx;
for (const f of hqFiles(process.argv[2])) vm.runInContext(fs.readFileSync(f, "utf8"), ctx, { filename: f });
const ev = code => vm.runInContext(code, ctx);
let now = 1000;
const frames = (n, ms = 16) => { for (let i = 0; i < n; i++) { const q = rafQ; rafQ = []; now += ms; q.forEach(f => f(now)); } };
const fire = (on, t, e) => (on[t] || []).forEach(f => f({ preventDefault() { e.prevented = true; }, target: {}, ...e }));
const photo = (name, w, h, type = "image/jpeg") => ({ name, type, px: [w, h] });
const out = {};

(async () => {
  // ---- the rules ------------------------------------------------------------------------------------------------
  out.tabs = ev(`["#gallery", "#GALLERY", "#galleries"].map(tabFromHash)`);
  ctx.__files = [photo("b 10.jpg", 1, 1), photo("b 9.png", 1, 1, "image/png"), photo("a.webp", 1, 1, "image/webp"),
    { name: "notes.txt", type: "text/plain" }, { name: "clip.mp4", type: "video/mp4" }, { name: "pic.gif", type: "image/gif" },
    { name: "IMG_1.JPG", type: "" }, { name: "heic.heic", type: "image/heic" }];
  out.accept = ev("(() => { const a = galAccept(__files); return { keep: a.keep.map(f => f.name), skipped: a.skipped, over: a.over, total: a.total }; })()");
  ctx.__many = Array.from({ length: 30 }, (_, i) => photo("p" + i + ".jpg", 1, 1));
  out.acceptMany = ev("(() => { const a = galAccept(__many); return [a.keep.length, a.skipped, a.over]; })()");
  out.names = ev(`["holiday 01.jpg", "a.b.png", ".jpg", "noext"].map(n => galName({ name: n }))`);
  out.layouts = ev(`[0, 1, 6, 13, 24, 30].map(n => ({ n, slots: galLayout(n) }))`);
  out.walls = ev("galWalls(GAL.room)");
  out.gal = ev("GAL");
  out.fits = ev("[[4000, 3000], [900, 1600], [1000, 1000], [6000, 1000], [0, 0]].map(([w, h]) => [w, h, galFit(w, h, 1.1, 1.1)])");
  out.steps = ev(`(() => { const s = GAL.start, r = GAL.room, walk = (inp, secs, p) => { p = { ...(p || s) }; for (let t = 0; t < secs; t += 0.05) galStep(p, inp, 0.05, r, p); return p; };
    return { fwd1: galStep(s, { fwd: 1 }, 0.1, r), back: galStep(s, { fwd: -1 }, 0.1, r), turn1: walk({ turn: 1 }, 1), strafe: galStep(s, { strafe: 1 }, 0.1, r),
      intoNorth: walk({ fwd: 1 }, 60), intoSouth: walk({ fwd: -1 }, 60), intoEast: walk({ fwd: 1 }, 60, { x: 0, z: 0, yaw: 90 }),
      corner: walk({ fwd: 1 }, 60, { x: 0, z: 0, yaw: 315 }), bigDt: galStep(s, { fwd: 1 }, 5, r), nanDt: galStep(s, { fwd: 1 }, NaN, r),
      over: galStep(s, { fwd: 9 }, 0.1, r), left: galStep({ x: 0, z: 0, yaw: 10 }, { turn: -1 }, 0.1, r), sameObj: (() => { const p = { ...s }; return galStep(p, { fwd: 1 }, 0.1, r, p) === p; })() }; })()`);
  out.ramp = ev("[galRamp(0, 1, 0.075, 0.15), galRamp(0, 1, 1, 0.15), galRamp(1, 0, 0.075, 0.15), galRamp(0, 1, 0.01, 0), galRamp(0, -1, 0.075, 0.15)]");
  out.keys = ev(`[{ key: "ArrowUp" }, { key: "W" }, { key: "s" }, { key: "a" }, { key: "ArrowRight" }, { key: "o" }, { key: "x" },
    { key: "w", ctrlKey: true }, { key: "d", metaKey: true }, { key: "a", altKey: true }, { key: "w", target: { tagName: "INPUT" } },
    { key: "w", target: { tagName: "TEXTAREA" } }, { key: "w", target: { tagName: "DIV", isContentEditable: true } }, { key: "w", target: { tagName: "BUTTON" } }].map(galKey)`);
  out.hud = ev(`[null, { n: 0, skipped: 3 }, { n: 5, done: 2, bad: 0, skipped: 0, over: 0 }, { n: 5, done: 5, bad: 1, skipped: 2, over: 0 },
    { n: 24, done: 24, bad: 0, skipped: 0, over: 6 }, { n: 1, done: 1, bad: 0, skipped: 0, over: 0 }].map(galHudText)`);
  // decoding: downscaled to the cap, the bitmap closed; a file nothing can read is null and its blob: URL revoked
  const dec = async (f, max) => { draws.length = 0; const c = await ctx.galDecode(f, max); return c ? [c.width, c.height, draws.slice()] : null; };
  out.decode = { big: await dec(photo("big.jpg", 4000, 3000), 1600), tall: await dec(photo("tall.jpg", 900, 2400), 1024),
    small: await dec(photo("small.jpg", 800, 600), 1600), closed };
  out.decode.broken = await dec({ name: "broken.jpg", type: "image/jpeg" }, 1600);
  out.decode.brokenBlobs = { ...blobs };
  imgOk = true; out.decode.viaImg = await dec({ name: "old-safari.jpg", type: "image/jpeg" }, 1600); imgOk = false;
  out.decode.blobs = { ...blobs };

  // ---- the page ---------------------------------------------------------------------------------------------------
  ev("galInit()");
  const hangs = () => byId["gal-cam"].children.filter(c => c.className.startsWith("gal-hang"));
  out.init = { walls: byId["gal-cam"].children.filter(c => c.className === "gal-wall").length, ghosts: hangs().length,
    ghostPlaques: hangs().every(h => h.querySelector(".gal-plaque").hidden), hud: byId["gal-hud"].textContent, folder: !byId["gal-pick-dir"].hidden,
    hint: byId["gal-hint"].textContent, state: byId["v-gallery"].dataset.state };
  byId["gal-pick"].onclick(); byId["gal-pick-dir"].onclick();
  out.buttons = [byId["gal-files"].clicks, byId["gal-dir"].clicks];
  // keys before the tab is shown do nothing
  ev("galStop()"); const k0 = {}; fire(winOn, "keydown", Object.assign(k0, { key: "w" })); frames(5);
  out.keysWhileHidden = { prevented: !!k0.prevented, pos: ev("({ ...galPos })"), raf: rafQ.length };
  ev("galStart()");
  out.started = { perspective: byId["gal-stage"].style.perspective, cam: byId["gal-cam"].style.transform };
  // pick: 3 photos, a broken jpg and a text file; the change handler empties the input so the same pick works again
  const picked = [photo("c.jpg", 3000, 2000), { name: "b broken.jpg", type: "image/jpeg" }, photo("a.png", 1000, 1500, "image/png"),
    photo("d.webp", 800, 800, "image/webp"), { name: "notes.txt", type: "text/plain" }];
  byId["gal-files"].files = picked; byId["gal-files"].value = "C:\\fakepath\\c.jpg";
  byId["gal-files"].onchange();
  out.loading = { state: byId["v-gallery"].dataset.state, frames: hangs().length, sheens: hangs().filter(h => h.querySelector(".gal-sheen")).length,
    hud: byId["gal-hud"].textContent, inputEmptied: byId["gal-files"].value === "" };
  for (let i = 0; i < 200 && byId["v-gallery"].dataset.state !== "room"; i++) await new Promise(r => setImmediate(r));
  out.room = { state: byId["v-gallery"].dataset.state, hud: byId["gal-hud"].textContent, classes: hangs().map(h => h.className),
    plaques: hangs().map(h => h.querySelector(".gal-plaque").textContent), photos: hangs().map(h => { const c = h.querySelector("canvas"); return c ? [c.width, c.height] : null; }),
    frameSizes: hangs().map(h => { const p = h.querySelector(".gal-pic").style; return [parseFloat(p.width), parseFloat(p.height)]; }) };
  // choosing again while the first choice still decodes: only the second one ends up on the walls
  const first = ctx.galLoad(Array.from({ length: 6 }, (_, i) => photo("old" + i + ".jpg", 100, 100)));
  const old = hangs();
  await ctx.galLoad([photo("new.jpg", 100, 100)]); await first;
  out.again = { plaques: hangs().map(h => h.querySelector(".gal-plaque").textContent), oldGone: old.every(h => !h.parent), state: byId["v-gallery"].dataset.state };
  // only things that aren't photos: back to the empty room, and the HUD says why
  await ctx.galLoad([{ name: "notes.txt", type: "text/plain" }]);
  out.nothing = { state: byId["v-gallery"].dataset.state, hud: byId["gal-hud"].textContent, ghosts: hangs().every(h => h.className.includes("ghost")) };
  await ctx.galLoad([photo("x.jpg", 100, 100)]);

  // walking: hold W, the room moves only while walking, and lets go when the key does
  const pos = () => ev("({ ...galPos })");
  const p0 = pos(); const kd = {}; fire(winOn, "keydown", Object.assign(kd, { key: "w" })); frames(60);
  out.walk = { prevented: !!kd.prevented, moved: p0.z - pos().z, looping: rafQ.length };
  fire(winOn, "keyup", { key: "w" }); frames(30); out.walk.stopsLooping = rafQ.length; out.walk.after = pos();
  const typing = {}; fire(winOn, "keydown", Object.assign(typing, { key: "w", target: { tagName: "INPUT" } })); frames(5);
  out.typing = { prevented: !!typing.prevented, looping: rafQ.length };
  fire(winOn, "keydown", { key: "o" }); out.pickKey = byId["gal-files"].clicks;
  // a key held when the window loses focus doesn't keep walking
  fire(winOn, "keydown", { key: "ArrowLeft" }); frames(3); fire(winOn, "blur", {}); frames(30); out.blurStops = rafQ.length;
  // drag: up walks forward, right turns right; letting go stops
  const st = byId["gal-stage"], p1 = pos(), ptr = (t, x, y) => fire(st.on, t, { pointerId: 7, button: 0, clientX: x, clientY: y, currentTarget: st });
  ptr("pointerdown", 500, 500); ptr("pointermove", 590, 410); frames(30);
  const turnedBy = (a, b) => (b.yaw - a.yaw + 360) % 360;  // clockwise, through 360
  out.drag = { forward: p1.z - pos().z > 0, turned: turnedBy(p1, pos()) > 0 && turnedBy(p1, pos()) < 180 }; ptr("pointerup", 590, 410); frames(30); out.drag.stops = rafQ.length;
  // reduced motion: 15° steps per key press, held keys don't spin
  reduced.matches = true; const y0 = pos().yaw;
  fire(winOn, "keydown", { key: "ArrowRight" }); fire(winOn, "keydown", { key: "ArrowRight", repeat: true }); frames(10);
  out.reduced = { step: (pos().yaw - y0 + 360) % 360, looping: rafQ.length };
  // ... and a sideways drag doesn't turn smoothly: one 15° step when it ends (#2202)
  const y1 = pos().yaw; ptr("pointerdown", 500, 500); ptr("pointermove", 700, 500); frames(10);
  out.reducedDrag = { during: (pos().yaw - y1 + 360) % 360 }; ptr("pointerup", 700, 500); frames(5);
  out.reducedDrag.after = (pos().yaw - y1 + 360) % 360; reduced.matches = false;
  // leaving the tab: no loop, no keys
  fire(winOn, "keydown", { key: "w" }); frames(2); ev("galStop()"); const p2 = pos(); frames(10); fire(winOn, "keydown", { key: "d" }); frames(10);
  out.stopped = { same: JSON.stringify(p2) === JSON.stringify(pos()), looping: rafQ.length };
  // the page going away frees the photos
  ev("galStart()"); const cv = hangs().map(h => h.querySelector("canvas")).filter(Boolean);
  fire(winOn, "pagehide", {});
  out.pagehide = { photos: hangs().filter(h => !h.className.includes("ghost")).length, ghosts: hangs().length,
    freed: cv.every(c => c.width === 0), state: byId["v-gallery"].dataset.state, hud: byId["gal-hud"].textContent,
    emptyHud: ev("galHudText(null)") };  // restored from the back/forward cache: the empty room, not a blank one
  process.stdout.write(JSON.stringify(out));
})().catch(e => { console.error(e && e.stack || e); process.exit(1); });
