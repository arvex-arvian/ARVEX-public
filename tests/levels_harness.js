// Loads dashboard/hq/hq-levels.js in node with a fake page, timers and WebSocket, and prints what it did as JSON.
// Used by tests/test_hq_levels.py; usage: node levels_harness.js <hq-levels.js>
"use strict";
const fs = require("fs");
const vm = require("vm");

const code = fs.readFileSync(process.argv[2], "utf8");

function page(hostname) {
  const sockets = [], timers = [], listeners = {};
  class FakeWebSocket {
    constructor(url) { this.url = url; this.closed = false; sockets.push(this); }
    close() { this.closed = true; }
  }
  const document = {
    hidden: false,
    addEventListener: (name, fn) => { (listeners[name] = listeners[name] || []).push(fn); },
    getElementById: () => null,
  };
  const ctx = vm.createContext({
    console, Date, Number, Math, Object, Array, String, JSON,
    document, location: { hostname }, WebSocket: FakeWebSocket, devicePixelRatio: 1,
    setTimeout: (fn, ms) => { timers.push({ fn, ms, live: true }); return timers.length; },
    clearTimeout: (id) => { if (id && timers[id - 1]) timers[id - 1].live = false; },
    requestAnimationFrame: () => 1, cancelAnimationFrame: () => {},
  });
  ctx.globalThis = ctx;
  vm.runInContext(code, ctx);
  const fire = (name) => (listeners[name] || []).forEach((fn) => fn());
  const runTimers = () => { const due = timers.filter((t) => t.live); due.forEach((t) => { t.live = false; t.fn(); }); return due.map((t) => t.ms); };
  return { L: ctx.HQ_LEVELS, sockets, timers, document, fire, runTimers };
}

const out = {};
const { L } = page("127.0.0.1");

out.urls = ["127.0.0.1", "localhost", "LOCALHOST", "dilshan.example-tailnet.ts.net", "", "127.0.0.1.evil.example", "::1"].map(L.levelsUrl);

const good = { t: 1793885600.123, mic: 0.02, echo: 0.01, threshold: 0.016, room: 0.004, state: "speaking" };
out.parsed = [
  JSON.stringify(good),
  JSON.stringify({ ...good, text: "hello" }),
  JSON.stringify({ ...good, state: "sleeping" }),
  JSON.stringify({ ...good, mic: "0.1" }),
  JSON.stringify({ ...good, mic: -1 }),
  '{"t":1,"mic":1e999,"echo":0,"threshold":0,"room":0,"state":"idle"}',
  JSON.stringify([good]),
  "not json",
  "null",
].map((t) => L.parseFrame(t));

const frames = [];
for (let i = 0; i <= 40; i++) L.keep(frames, good, i * 1000);
out.kept = [frames.length, frames[0].at, frames[frames.length - 1].at];
const many = [];
for (let i = 0; i < 2000; i++) L.keep(many, good, i);
out.capped = many.length;
out.top = [L.scaleTop([]), L.scaleTop([{ mic: 0.3, echo: 0.1, threshold: 0.2 }])];
out.y = [L.yOf(0, 0.04, 108), L.yOf(0.04, 0.04, 108), L.yOf(1, 0.04, 108)];

// on this PC: one socket to the loopback feed, a quiet retry every 5 s after it closes, none while hidden
{
  const p = page("127.0.0.1");
  p.L.start();
  p.L.start(); // a second start (tab clicked again) opens no second socket
  out.local = { urls: p.sockets.map((s) => s.url) };
  out.local.connecting = p.L.statusText(p.L.state, 0);
  p.sockets[0].onclose();
  out.local.down = p.L.statusText(p.L.state, 0);
  out.local.retries = p.runTimers();
  out.local.after = p.sockets.length;
  p.sockets[1].onerror();
  p.sockets[1].onclose();
  p.sockets[1].onclose(); // a second close event schedules nothing more
  out.local.pending = p.timers.filter((t) => t.live).map((t) => t.ms);
  p.document.hidden = true;
  p.fire("visibilitychange");
  out.local.hiddenPending = p.timers.filter((t) => t.live).length;
  out.local.hiddenRetries = p.runTimers();
  out.local.hiddenSockets = p.sockets.length;
  p.document.hidden = false;
  p.fire("visibilitychange");
  out.local.visibleSockets = p.sockets.length;
  const ws = p.sockets[p.sockets.length - 1];
  ws.onopen();
  ws.onmessage({ data: JSON.stringify(good) });
  ws.onmessage({ data: JSON.stringify({ ...good, words: "hi" }) });
  out.local.frames = p.L.state.frames.length;
  out.local.live = p.L.statusText(p.L.state, p.L.state.frames[0].at);
  out.local.stale = p.L.statusText(p.L.state, p.L.state.frames[0].at + 5000);
  p.document.hidden = true;
  p.fire("visibilitychange");
  out.local.closedWhenHidden = ws.closed;
  p.document.hidden = false;
  p.fire("visibilitychange");
  const again = p.sockets[p.sockets.length - 1];
  p.L.stop();
  out.local.closedOnStop = again.closed;
  out.local.pendingAfterStop = p.timers.filter((t) => t.live).length;
  p.fire("visibilitychange");
  out.local.socketsAfterStop = p.sockets.length;
}

// a hidden page opening WATCH waits until it is visible
{
  const p = page("localhost");
  p.document.hidden = true;
  p.L.start();
  out.hiddenStart = p.sockets.length;
  p.document.hidden = false;
  p.fire("visibilitychange");
  out.hiddenThenShown = p.sockets.map((s) => s.url);
}

// the tailnet page never connects, and says why
{
  const p = page("dilshan.example-tailnet.ts.net");
  p.L.start();
  p.fire("visibilitychange");
  out.tailnet = { sockets: p.sockets.length, timers: p.timers.length, text: p.L.statusText(p.L.state, 0) };
}

process.stdout.write(JSON.stringify(out));
