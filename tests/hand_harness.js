// Runs dashboard/hq/hq-gestures.js in node with made-up hand landmarks and prints what each gesture does, as JSON.
// Used by tests/test_hq_hand.py; usage: node hand_harness.js <hq-gestures.js>
"use strict";
const fs = require("fs");
const vm = require("vm");

const ctx = vm.createContext({ Math });
ctx.globalThis = ctx;
vm.runInContext(fs.readFileSync(process.argv[2], "utf8"), ctx);
const { tracker } = ctx.HQ_GESTURES;
const { hand } = require("./hand_shapes.js");
// play frames at 30 per second: steps = [[kind or null, cx, cy, panelOpen?], ...]; returns every action in order
function play(steps, t0 = 0) {
  const feed = tracker(), out = [];
  steps.forEach((s, i) => {
    const t = t0 + i * 33;   // starts at 0 on purpose: 0 is a real time too
    feed(s[0] ? hand(s[0], s[1], s[2]) : null, t, !!s[3], 1).forEach(a => out.push(a.act + (a.dir ? (a.dir > 0 ? "+" : "-") : "")));
  });
  return out;
}
const hold = (kind, n, cx = 0.5, cy = 0.5, open = false) => Array.from({ length: n }, () => [kind, cx, cy, open]);
const move = (kind, n, x0, x1, y0 = 0.5, y1 = 0.5) =>
  Array.from({ length: n }, (_, i) => [kind, x0 + (x1 - x0) * i / (n - 1), y0 + (y1 - y0) * i / (n - 1)]);

const r = {};
r.shapes = Object.fromEntries(["open", "bunch", "fist"].map(k => {
  const s = ctx.HQ_GESTURES.shape(hand(k, 0.5, 0.5), 1);
  return [k, { open: s.open, bunch: Math.round(s.bunch * 100) / 100 }];
}));
r.swipeToUsersRight = play([...hold("open", 3, 0.7), ...move("open", 7, 0.7, 0.4)]);   // camera x falls
r.swipeToUsersLeft = play([...hold("open", 3, 0.4), ...move("open", 7, 0.4, 0.7)]);
r.swipeAndSwingBack = play([...hold("open", 6, 0.7), ...move("open", 7, 0.7, 0.4), ...move("open", 7, 0.4, 0.7)]);
r.twoSwipes = play([...hold("open", 6, 0.7), ...move("open", 7, 0.7, 0.4), ...move("open", 30, 0.4, 0.7), ...move("open", 7, 0.7, 0.4)]);   // slow way back
r.backAfterTheReturnTime = play([...hold("open", 6, 0.7), ...move("open", 7, 0.7, 0.4), ...hold("open", 35, 0.4), ...move("open", 7, 0.4, 0.7)]);
r.handComesIn = play([...hold(null, 5), ["open", 0.4, 0.5], ["open", 0.6, 0.5], ["open", 0.8, 0.5], ...hold("open", 20, 0.8)]);   // jumps into view
r.slowDrift = play(move("open", 40, 0.7, 0.4));
r.upAndDown = play(move("open", 7, 0.5, 0.55, 0.3, 0.7));
r.fistSwipe = play(move("fist", 7, 0.7, 0.4));
r.pinchThenBurst = play([...hold("open", 3), ...hold("bunch", 10), ...hold("open", 5)]);
r.openHandAlone = play(hold("open", 30));
r.pinchWithPanelOpen = play([...hold("open", 3, 0.5, 0.5, true), ...hold("bunch", 5, 0.5, 0.5, true)]);
r.pinchHeldThenLate = play([...hold("bunch", 5), ...hold("fist", 60), ...hold("open", 5)]);   // open 2 s after letting go
r.pinchThenSwipe = play([...hold("bunch", 5), ...hold("fist", 60, 0.7), ...move("open", 7, 0.7, 0.4)]);   // after the burst time
r.pinchThenHandGone = play([...hold("bunch", 5), ...hold(null, 140)]);
r.longPinchStaysPicked = play([...hold("bunch", 150), ...hold("open", 5)]);
// #1223: what broke on Dilshan's real test
const mix = (n, a0, a1) => Array.from({ length: n }, (_, i) => [["mix", a0 + (a1 - a0) * i / (n - 1)], 0.5, 0.5]);
r.pinchThenSlowRelax = play([...hold("open", 3), ...hold("bunch", 10), ...mix(45, 0, 1), ...hold("open", 10)]);   // 1.5 s to open up
r.pinchThenQuickBurst = play([...hold("open", 3), ...hold("bunch", 10), ...mix(4, 0, 1), ...hold("open", 5)]);
r.flatSwipe = play([...hold("flat", 3, 0.7), ...move("flat", 9, 0.7, 0.5)]);   // fingers together, 0.2 of the frame in 0.3 s
r.flatHandIsNotAPinch = play(hold("flat", 30));
r.swipeWithADroppedFrame = play([...hold("flat", 3, 0.7), ...move("flat", 4, 0.7, 0.62), [null], ...move("flat", 4, 0.58, 0.5)]);
r.slowReturnIsNotASwipe = play(move("flat", 30, 0.4, 0.7));
// the real landmarks from his video: swipe, swipe back, pinch, burst open
const fx = JSON.parse(fs.readFileSync(require("path").join(__dirname, "fixtures", "hand_img0994.json"), "utf8"));
{ const feed = tracker(), out = []; let open = false;
  fx.frames.forEach(f => feed(f.lm ? f.lm.map(q => ({ x: q[0], y: q[1] })) : null, f.t, open, fx.aspect).forEach(a => {
    if (a.act === "expand") open = true; if (a.act === "close") open = false;
    out.push(a.act + (a.dir ? (a.dir > 0 ? "+" : "-") : "")); }));
  r.realVideo = out; }
// #1225: his iPhone retest (hand right up to the phone, flicking from the wrist): every action with its time in s
const rt = JSON.parse(fs.readFileSync(require("path").join(__dirname, "fixtures", "hand_retest_1225.json"), "utf8"));
{ const feed = tracker(), out = []; let open = false;
  rt.frames.forEach(f => feed(f.lm ? f.lm.map(q => ({ x: q[0], y: q[1] })) : null, f.t, open, rt.aspect).forEach(a => {
    if (a.act === "expand") open = true; if (a.act === "close") open = false;
    out.push([Math.round(f.t / 100) / 10, a.act + (a.dir ? (a.dir > 0 ? "+" : "-") : "")]); }));
  r.realRetest = out; }
// the same hand seen by a 640x480 laptop camera and by a 480x640 portrait phone camera gives the same shape
{ const h = hand("bunch", 0.5, 0.5), sh = (pts, asp) => { const s = ctx.HQ_GESTURES.shape(pts, asp); return [s.bunch, s.gap, s.size].map(v => v.toFixed(3)).join(" ") };
  r.landscapeShape = sh(h.map(q => ({ x: q.x, y: q.y / 0.75 })), 0.75);
  r.portraitShape = sh(h.map(q => ({ x: q.x, y: q.y / (4 / 3) })), 4 / 3); }
console.log(JSON.stringify(r));
