// Loads dashboard/hq/hq-theme.js (and hq-levels.js after it, like the page) in node with a fake page, feeds it theme
// messages and prints what it did as JSON. Used by tests/test_hq_theme.py.
// usage: node hq_theme_harness.js <hq-theme.js> <hq-levels.js> <messages.json>
"use strict";
const fs = require("fs");
const vm = require("vm");

const [themeJs, levelsJs, messagesJson] = process.argv.slice(2);
const { themes, off } = JSON.parse(fs.readFileSync(messagesJson, "utf8"));

function page(hostname = "127.0.0.1") {
  const byId = {}, head = [], sockets = [], listeners = {}, timers = [];
  const document = {
    hidden: false,
    head: { appendChild: (el) => { head.push(el); byId[el.id] = el; } },
    getElementById: (id) => byId[id] || null,
    createElement: (tag) => {
      const el = { tag, id: "", textContent: "" };
      el.remove = () => { head.splice(head.indexOf(el), 1); delete byId[el.id]; };
      return el;
    },
    addEventListener: (name, fn) => { (listeners[name] = listeners[name] || []).push(fn); },
  };
  class FakeWebSocket { constructor(url) { this.url = url; sockets.push(this); } close() {} }
  const ctx = vm.createContext({
    console, Date, Number, Math, Object, Array, String, JSON, document, location: { hostname },
    WebSocket: FakeWebSocket, devicePixelRatio: 1, clearTimeout: () => {},
    setTimeout: (fn, ms) => { timers.push(ms); return timers.length; },
    requestAnimationFrame: () => 1, cancelAnimationFrame: () => {},
  });
  ctx.globalThis = ctx;
  vm.runInContext(fs.readFileSync(themeJs, "utf8"), ctx);
  vm.runInContext(fs.readFileSync(levelsJs, "utf8"), ctx);
  const style = () => { const s = byId[ctx.HQ_THEME.STYLE_ID]; return s ? s.textContent : null; };
  const fire = (name) => (listeners[name] || []).forEach((fn) => fn());
  return { T: ctx.HQ_THEME, L: ctx.HQ_LEVELS, head, sockets, style, fire, timers, document };
}

const out = {};
let p = page();
const first = themes[0].palette;

out.applied = themes.map((m) => { const ok = p.T.onMessage(JSON.stringify(m)); return { ok, css: p.style(), styles: p.head.length }; });
out.offOk = p.T.onMessage(JSON.stringify(off));
out.afterOff = [p.style(), p.head.length];
out.offAgain = [p.T.apply(null), p.style()];

// nothing that isn't a checked theme message changes the look
p.T.apply(first);
const before = p.style();
const bad = [
  { ...first, primary: "#ABCDEF" },
  { ...first, primary: "red" },
  { ...first, primary: "#000000}body{display:none" },
  { ...first, extra: "#000000" },
  Object.fromEntries(Object.entries(first).filter(([k]) => k !== "glow")),
  [first],
  "#000000",
];
out.badPalettes = bad.map((pal) => p.T.apply(pal));
out.badMessages = [
  "not json",
  "null",
  JSON.stringify({ type: "face", palette: first }),
  JSON.stringify({ type: "theme" }),
  JSON.stringify({ t: 1, mic: 0, echo: 0, threshold: 0, room: 0, state: "idle" }),
].map((t) => p.T.onMessage(t));
out.unchanged = p.style() === before;
out.mix = [p.T.mix("#000000", "#ffffff", 0.2), p.T.mix("#04120f", "#22e6a0", 0.2), p.T.mix("#123456", "#abcdef", 0)];

// the /levels socket hands a theme message to HQ_THEME and keeps frames for the chart as before
p = page();
p.L.start();
const ws = p.sockets[0];
ws.onopen();
ws.onmessage({ data: JSON.stringify({ t: 1, mic: 0.01, echo: 0, threshold: 0.02, room: 0, state: "idle" }) });
out.socketFrame = [p.L.state.frames.length, p.style()];
ws.onmessage({ data: JSON.stringify(themes[1]) });
out.socketTheme = [p.L.state.frames.length, p.style() === p.T.rules(themes[1].palette)];
ws.onmessage({ data: JSON.stringify(off) });
out.socketOff = p.style();
p.L.stop();

// HQ's own theme-only socket: opened when the page has loaded, whatever tab is open, and kept up
p = page();
out.beforeLoad = p.sockets.length;
p.fire("DOMContentLoaded");
const link = p.sockets[0];
out.linkUrl = link && link.url;
link.onmessage({ data: JSON.stringify(themes[2]) });
out.linkTheme = p.style() === p.T.rules(themes[2].palette);
link.onmessage({ data: JSON.stringify(off) });
out.linkOff = p.style();
link.onclose(); // ARVEX stopped: try again later, not at once
out.linkRetry = [p.timers.slice(), p.sockets.length];
link.onclose(); // a second close of the same old socket schedules nothing more
out.linkRetryOnce = p.timers.length;

// a page loaded in the background connects only once it is in view
p = page();
p.document.hidden = true;
p.fire("DOMContentLoaded");
out.hiddenNothing = [p.sockets.length, p.timers.length];
p.document.hidden = false;
p.fire("visibilitychange");
out.visibleAgain = p.sockets.length;

// the tailnet page opens nothing at all
p = page("dilshan.example-tailnet.ts.net");
p.fire("DOMContentLoaded");
out.tailnet = [p.sockets.length, p.timers.length];

console.log(JSON.stringify(out));
