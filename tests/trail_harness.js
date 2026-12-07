// Runs the direction maths of web/trail.js (#1213) in node and prints the results as JSON.
const trail = require(process.argv[2]);
const T = { arc: 0.18, inset: 0.06 };
const W = 1000, H = 600, core = { x: 500, y: 250 };
const rect = (x, y, width, height) => ({ x, y, width, height });
const dir = (p) => ({ // which side each end sits on, from the middle of the canvas
  start: p.start.core ? "core" : (Math.abs(p.start.x - 500) > Math.abs(p.start.y - 300) * 1.5 ? (p.start.x < 500 ? "left" : "right") : (p.start.y < 300 ? "up" : "down")),
  end: p.end.core ? "core" : (Math.abs(p.end.x - 500) > Math.abs(p.end.y - 300) * 1.5 ? (p.end.x < 500 ? "left" : "right") : (p.end.y < 300 ? "up" : "down")),
});
const out = {};
const left = rect(-1920, 0, 1920, 1080), main = rect(0, 0, 2560, 1440), right = rect(2560, 0, 1080, 1920);
const laptop = rect(0, 1440, 1920, 1080);
// Face on the main screen; a window goes from main to the left screen, then right to main.
out.faceMain_toLeft = dir(trail.plan({ old: main, new: left }, { x: 1280, y: 720 }, W, H, core, T));
out.faceMain_leftToMain = dir(trail.plan({ old: left, new: main }, { x: 1280, y: 720 }, W, H, core, T));
out.faceMain_mainToRight = dir(trail.plan({ old: main, new: right }, { x: 1280, y: 720 }, W, H, core, T));
out.faceMain_toLaptopBelow = dir(trail.plan({ old: main, new: laptop }, { x: 1280, y: 720 }, W, H, core, T));
// Face on the left screen; window moves between main and right (face on neither).
out.faceLeft_mainToRight = dir(trail.plan({ old: main, new: right }, { x: -960, y: 540 }, W, H, core, T));
// Face position unknown: the trail runs the way the window moved.
out.unknown_leftToMain = dir(trail.plan({ old: left, new: main }, null, W, H, core, T));
out.unknown_mainToLaptop = dir(trail.plan({ old: main, new: laptop }, null, W, H, core, T));
// The arc bows up for a sideways move, right for a vertical one; endpoints are inset from the edge.
const side = trail.plan({ old: left, new: main }, null, W, H, core, T);
out.arcUp = side.ctrl.y < Math.min(side.start.y, side.end.y) + 1;
const vert = trail.plan({ old: main, new: laptop }, null, W, H, core, T);
out.arcRight = vert.ctrl.x > Math.max(vert.start.x, vert.end.x) - 1;
out.inset = side.start.x >= 0.06 * W - 1e-6 && side.end.x <= 0.94 * W + 1e-6;
// Bad messages give no trail.
out.bad = [null, {}, { old: main }, { old: main, new: rect(0, 0, 0, 10) }, { old: main, new: rect(NaN, 0, 10, 10) }]
  .map((m) => trail.plan(m, null, W, H, core, T));
// Playing: nothing is left once the duration has passed, and a replaced trail is gone after its fade.
const tk = { count: 3, duration: 1.0, fadeIn: 0.15, fadeOut: 0.2, stagger: 0.35, spread: 0.06, arc: 0.18, inset: 0.06,
  ghosts: 2, alpha: 0.9, replaceFade: 0.15 };
let seed = 1; const rand = () => { seed = (seed * 16807) % 2147483647; return seed / 2147483647; };
const t = new trail.Trail(tk, side, 100, rand);
let adds = 0, maxAlpha = 0;
const add = (x, y, s, c, a) => { adds++; maxAlpha = Math.max(maxAlpha, a); };
for (let i = 0; i < 50; i++) { t.step(0.01); t.draw(add, 1, 400, 1, [1, 1, 1], [1, 1, 1]); }
out.midAdds = adds > 0; out.maxAlpha = maxAlpha <= 0.9 + 1e-9;
out.doneEarly = t.done;
for (let i = 0; i < 60; i++) t.step(0.01);
out.doneLate = t.done;
adds = 0; t.draw(add, 1, 400, 1, [1, 1, 1], [1, 1, 1]);
out.nothingAfter = adds === 0;
const r = new trail.Trail(tk, side, 10, rand);
r.replace(); r.step(0.16);
out.replacedGone = r.done;
out.calm = [0, 0.4, 0.8].map((a) => +trail.calmLevel(a, 0.8).toFixed(3));
console.log(JSON.stringify(out));
