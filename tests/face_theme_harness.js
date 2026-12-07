// Builds each face design in node with a no-op canvas and a fake clock, gives it a theme palette (#1239), and
// prints the colours it draws with as JSON for tests/test_web_theme.py: themed, back to today's look with
// null, and kept through state changes.
// usage: node face_theme_harness.js <reduced: 0|1> <face-tokens.js ... head.js ... every design part, in page order>
"use strict";

const noop = () => {};
const ctx = new Proxy({}, {
  get: (target, key) => {
    if (key in target) return target[key];
    if (key === "createRadialGradient" || key === "createLinearGradient") return () => ({ addColorStop: noop });
    if (key === "createImageData") return (w, h) => ({ data: new Uint8ClampedArray(w * h * 4) });
    if (key === "measureText") return () => ({ width: 10 });
    return noop;
  },
  set: (target, key, value) => { target[key] = value; return true; },
});
const canvas = () => ({ clientWidth: 320, clientHeight: 240, width: 0, height: 0, getContext: () => ctx,
                        addEventListener: noop });

const [reduced, ...parts] = process.argv.slice(2);
let frames = [];
let clock = 0;
Object.assign(globalThis, {
  window: globalThis, innerWidth: 320, innerHeight: 240, devicePixelRatio: 1, location: { search: "" },
  document: { hidden: false, createElement: canvas },
  matchMedia: () => ({ matches: reduced === "1" }),
  addEventListener: noop, removeEventListener: noop,
  requestAnimationFrame: (cb) => { frames.push(cb); return frames.length; },
  Path2D: class { moveTo() {} lineTo() {} closePath() {} rect() {} },
});
Object.defineProperty(globalThis, "performance", { value: { now: () => clock }, configurable: true, writable: true });
for (const part of parts) require(require("path").resolve(part));

const run = (seconds) => {
  for (let i = 0; i < Math.round(seconds * 60); i++) {
    clock += 1000 / 60;
    const due = frames;
    frames = [];
    for (const cb of due) cb(clock);
  }
};
const hex = (h) => [1, 3, 5].map((at) => parseInt(h.slice(at, at + 2), 16));
const PALETTE = Object.fromEntries(Object.entries({
  primary: "#1f8cf0", secondary: "#22e6a0", listen: "#4dffc4", think: "#ffb04a",
  speak: "#3cb4ff", core: "#2ee89a", glow: "#7affd9", background: "#04120f",
}).map(([slot, h]) => [slot, hex(h)]));
const copy = (o) => JSON.parse(JSON.stringify(o));
const C = window.ArvexContour;
// The colours each design draws with, by the names its tokens use.
const colours = {
  contour: (f) => ({ idle: C.TOKENS.states.idle.color, listening: C.TOKENS.states.listening.color,
    thinking: C.TOKENS.states.thinking.color, speaking: C.TOKENS.states.speaking.color, core: C.TOKENS.coreColor,
    coreHot: C.TOKENS.coreHot, vein: C.TOKENS.vein, blue: C.TOKENS.landscape.blue, gold: C.TOKENS.landscape.gold,
    background: C.TOKENS.background, tvIdle: C.TV_STATES.idle.color,
    glBlue: C.BLUE.map((c) => Math.round(c * 255)), glGold: C.GOLD.map((c) => Math.round(c * 255)), drawn: f.v.color }),
  hologram: (f) => Object.assign({ drawn: f.color }, f.theme.live),
  jarvis: (f) => Object.assign({ drawn: f.color }, f.theme.live),
  lifelike: (f) => Object.assign({ drawn: f.color, bgShown: f.bgShown }, f.theme.live),
};
const round = (o) => Object.fromEntries(Object.entries(o).map(([k, c]) => [k, Array.from(c, (x) => +x.toFixed(3))]));
const exact = (o) => Object.fromEntries(Object.entries(o).map(([k, c]) => [k, Array.from(c)]));  // "off" must be exact

const out = { sharedBefore: copy({ states: window.ArvexHead.STATES, base: C.THEME_BASE }) };
for (const name of ["contour", "hologram", "jarvis", "lifelike"]) {
  const face = new window.ArvexFaces[name](canvas());
  run(1);
  const r = out[name] = { today: exact(colours[name](face)) };
  face.setPalette(PALETTE);                       // eased, unless reduced motion makes it instant
  r.atOnce = round(colours[name](face));
  run(1);
  r.themed = round(colours[name](face));
  face.setState("listening");
  run(1);
  r.listening = round(colours[name](face));
  face.setState("idle");
  face.setPalette(null);
  run(0.1);
  r.halfway = round(colours[name](face));
  run(2);
  r.off = exact(colours[name](face));
  face.setPalette(PALETTE, true);                 // a design shown mid-theme gets it at once
  run(1 / 60);
  r.instant = round(colours[name](face));
  face.setPalette(null, true);
  face.destroy();
}
out.sharedAfter = copy({ states: window.ArvexHead.STATES, base: C.THEME_BASE });
out.palette = PALETTE;
process.stdout.write(JSON.stringify(out) + "\n", () => process.exit(0));
