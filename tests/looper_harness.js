// Drives prototypes/air-drums/looper.js (#1275) in node with a fake clock, page and keyboard.
// Usage: node looper_harness.js <looper.js> <scenario>. Prints one JSON object.
"use strict";
const fs = require("fs");
const vm = require("vm");

const [file, scenario] = process.argv.slice(2);
let now = 0, nextId = 1;
const pending = new Map(); // id -> {at, fn}
const msg = { textContent: "" };
const keys = [];
const played = [];
const PADS = [{ n: "snare" }, { n: "kick" }];
const window = {
  addEventListener: (type, fn) => { if (type === "keydown") keys.push(fn); },
};
window.airDrums = { PADS, hit: (pad, v) => { played.push({ name: pad.n, at: now }); window.drumLoop.note(pad, v); } };
const sandbox = {
  window, document: { getElementById: () => msg }, performance: { now: () => now },
  setTimeout: (fn, ms) => { const id = nextId++; pending.set(id, { at: now + ms, fn }); return id; },
  clearTimeout: (id) => { pending.delete(id); },
};
vm.runInNewContext(fs.readFileSync(file, "utf-8"), sandbox);

function press(key) { for (const fn of keys) fn({ key, repeat: false }); }
function advance(ms) {
  const end = now + ms;
  for (;;) {
    let first = null;
    for (const [id, t] of pending) if (t.at <= end && (!first || t.at < first[1].at)) first = [id, t];
    if (!first) break;
    pending.delete(first[0]);
    now = first[1].at;
    first[1].fn();
  }
  now = end;
}
function hitByHand(name) { window.airDrums.hit(PADS.find((p) => p.n === name), 1); }

const out = {};
if (scenario === "loop_while_recording") {
  press("r");
  hitByHand("snare"); advance(500); hitByHand("kick"); advance(500); // a 1 s take, 2 hits
  played.length = 0;
  press("l"); // L without R first
  out.recording = window.drumLoop.recording;
  out.looping = window.drumLoop.looping;
  advance(2900);
  out.played = played.length; // rounds start at 1 s, 2 s and 3 s: 3 rounds of 2 hits, not a pile of copies
  out.notes = window.drumLoop.notes.length; // the replay isn't recorded on top
  out.pending = pending.size;
  out.msg = msg.textContent;
} else if (scenario === "long_loop") {
  press("r"); hitByHand("snare"); advance(250); hitByHand("kick"); advance(250); press("r");
  press("l");
  advance(60 * 60 * 1000); // an hour of looping
  out.timers = window.drumLoop.timers;
  out.pending = pending.size;
  press("l");
  out.afterStop = pending.size;
  out.looping = window.drumLoop.looping;
}
process.stdout.write(JSON.stringify(out));
