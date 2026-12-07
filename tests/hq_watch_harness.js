// Renders HQ's WATCH tab and the standalone bug-watch-full.html from one feed in node, and prints both as JSON.
// Used by tests/test_hq_watch.py; usage: node hq_watch_harness.js <dashboard/hq folder>
"use strict";
const fs = require("fs");
const path = require("path");
const vm = require("vm");
const { WATCH, hqFiles } = require("./hq_files.js");

const dir = process.argv[2];
const read = name => fs.readFileSync(path.join(dir, name), "utf8");
const NOW = Date.UTC(2026, 10, 6, 2, 0, 0), nowS = NOW / 1000;
class FixedDate extends Date {
  constructor(...a) { if (a.length) super(...a); else super(NOW); }
  static now() { return NOW; }
}
const base = { console, Date: FixedDate, URL, Number, Math, Set, Map, Object, Array, String, JSON, Promise };

const feed = {
  beat: nowS - 30,
  health: { running: true, ram_free_gb: 3.5, ram_total_gb: 32, cpu: 72, vitals: [[nowS - 120, 20, 3.1, 1.5], [nowS - 30, 72, 3.5, 5]] },
  metrics: { turns: [[nowS - 600, 0.6, 1.8, 2.4, false], [nowS - 300, null, 1.0, 1.5, true], [nowS - 100, 0.8, 3.0, 9.5, false]],
    heard: [[nowS - 500, 0.3]], barge: [[nowS - 200, 0.1, 0.04, 0.01, 0.01]], mic_bg: [[nowS - 50, 0.0123]], echo: [],
    tokens: [[nowS - 90, 16000, 300, 4]], count: { wakes: 3, sleeps: 2, starts: 1, typed: 1, spoken: 2, corrected: 1, no: 0 },
    started_at: nowS - 3600, echo_on: true, echo_delay: 110, phone: true, face: true, whisper: "small.en", threshold: 0.45,
    state: "Awake", states: [[nowS - 700, "Awake"]] },
  spend: { today: 0.12, month: 0.94, left: 3.5, start: 20, answers_today: 6, series: [[nowS - 500, 0.05], [nowS - 100, 0.12]], by_kind: [["chat · claude", 6, 0.12]] },
  events: [{ at: nowS - 200, kind: "WARNING", line: "Lost the PC's sound" }, { at: nowS - 100, kind: "ERROR", line: "No reply" }],
};
const office = { tickets: [{ number: 9, title: "A bug", kind: "Bug", url: "https://gitea.example.ts.net/a/b/issues/9", updated: "Fri 6 Nov" }] };
const oldList = [{ n: 919, title: "Old list", at: "2026-10-28 12:51" }];

// HQ: the real hq.js, asked for its WATCH view
function hq(F, data, tk) {
  const ctx = vm.createContext({ ...base, HQ_NO_START: true });
  WATCH.forEach(f => vm.runInContext(read(f), ctx));
  for (const file of hqFiles(dir)) vm.runInContext(fs.readFileSync(file, "utf8"), ctx);  // core, tabs, hq.js
  ctx.__f = F; ctx.__d = data; ctx.__t = tk;
  return vm.runInContext("DATA = __d; feedTried = true; watchView(__f, __t, Date.now())", ctx);
}

// standalone: the page's own script, with a fake page and network
async function standalone(F, data, tk) {
  const page = read("bug-watch-full.html"), root = { innerHTML: "", querySelector: () => null, querySelectorAll: () => [] };
  const srcs = [...page.matchAll(/<script src="([^"]+)"/g)].map(m => m[1]);
  const inline = [...page.matchAll(/<script>([\s\S]*?)<\/script>/g)].map(m => m[1]);
  const reply = body => ({ ok: body !== null, status: body === null ? 404 : 200, json: async () => body });
  const fetch = async u => reply(u.endsWith("events.json") ? F : u.endsWith("tickets.json") ? tk : u.endsWith("data.json") ? data : null);
  const ctx = vm.createContext({ ...base, fetch, setInterval: () => 0, document: { getElementById: () => root } });
  srcs.forEach(s => vm.runInContext(read(s), ctx));
  inline.forEach(s => vm.runInContext(s, ctx));
  for (let i = 0; i < 20 && !root.innerHTML; i++) await new Promise(r => setImmediate(r));
  return root.innerHTML;
}

// the charts: BugWatch.render on a root whose canvases have a size and a 2d context that records each call, the text drawn
// and the colour of each filled box
function paint(F) {
  const ctx = vm.createContext({ ...base });
  WATCH.forEach(f => vm.runInContext(read(f), ctx));
  const canvases = {}, root = { innerHTML: "", querySelectorAll: () => [] };
  root.querySelector = sel => {
    const id = sel.slice(1);
    if (!sel.startsWith("#") || !root.innerHTML.includes('<canvas id="' + id + '"')) return null;
    if (canvases[id]) return canvases[id].el;
    const rec = canvases[id] = { calls: 0, bad: [], texts: [], fills: [] };
    const g = new Proxy({}, { get: (o, k) => (k in o ? o[k] : (...a) => {
      rec.calls++;
      if (a.some(v => typeof v === "number" && !Number.isFinite(v))) rec.bad.push(String(k) + "(" + a.join(", ") + ")");
      if (k === "fillText") rec.texts.push(String(a[0]));
      if (k === "fillRect") rec.fills.push(String(o.fillStyle));
      return k === "measureText" ? { width: String(a[0]).length * 6 } : undefined;
    }) });
    rec.el = { clientWidth: 320, clientHeight: 160, getContext: () => g };
    return rec.el;
  };
  try {
    ctx.BugWatch.render(root, F, ctx.BugWatch.tickets(null, null), NOW, { tried: true });
  } catch (e) {
    return { error: String(e && e.stack || e) };
  }
  return { canvases: Object.fromEntries(Object.entries(canvases).map(([id, r]) => [id, { calls: r.calls, bad: r.bad, texts: r.texts, fills: r.fills }])) };
}
// BugWatch.render twice on a root that keeps one element per class once it's drawn, as a browser does: is the health
// frame the same element after the second render, and how often was the whole root rewritten
function keep(F) {
  const ctx = vm.createContext({ ...base });
  WATCH.forEach(f => vm.runInContext(read(f), ctx));
  let html = "", writes = 0;
  const made = {}, root = { querySelectorAll: () => [] };
  Object.defineProperty(root, "innerHTML", { get: () => html, set: v => { html = v; writes++; for (const k in made) delete made[k]; } });
  root.querySelector = sel => {
    if (!sel.startsWith(".") || !html.includes('class="' + sel.slice(1) + '"')) return null;
    return (made[sel] = made[sel] || { innerHTML: "" });
  };
  ctx.BugWatch.render(root, F, ctx.BugWatch.tickets(null, null), NOW, { tried: true });
  const frame = root.querySelector(".bw-health");
  ctx.BugWatch.render(root, F, ctx.BugWatch.tickets(null, null), NOW + 60e3, { tried: true });
  return { writes, sameFrame: !!frame && root.querySelector(".bw-health") === frame,
    rebuilt: root.querySelector(".bw-main").innerHTML.includes("ARVEX bug watch") };
}
// rows of the wrong length or type, as a half-written or older feed could have them
const odd = { beat: nowS, health: { running: true, ram_total_gb: "x", vitals: [[nowS - 60], [nowS, "x", null], "no", null] },
  metrics: { turns: [[nowS - 50], [nowS - 40, null, null, null, false], ["a", "b", "c", "d"]], heard: [[], [nowS, "x"]],
    barge: [[nowS], [nowS, "x", null]], tokens: [[nowS], [nowS, null, "y"]], states: [[null], [nowS - 30, "Weird"], [nowS - 20]],
    threshold: "x", count: null },
  spend: { today: "x", series: [["x", "y"], [nowS]], by_kind: [["x"], [null, "a", "b"], "s", null] },
  events: [{ at: "x", kind: null }, null, { at: nowS, kind: "ERROR", line: 5 }] };

(async () => {
  const cases = { live: [feed, office, oldList], oldTickets: [feed, null, oldList], noFeed: [null, null, null],
    empty: [{ beat: nowS, health: {}, metrics: {}, spend: null, events: [] }, office, []],
    // a spoken answer whose text time the log wrote as "-"; then none of them with one
    noTextTime: [{ ...feed, metrics: { ...feed.metrics, turns: [[nowS - 90, null, 1.0, 3.0, false], [nowS - 60, 1.0, 2.0, 4.0, false]] } }, office, []],
    noTextTimeAll: [{ ...feed, metrics: { ...feed.metrics, turns: [[nowS - 90, null, 1.0, 3.0, false]] } }, office, []],
    // ARVEX running after midnight: the feed reads only today's log, so it has no state yet
    noStateToday: [{ ...feed, metrics: { ...feed.metrics, state: null, states: [] } }, office, []] };
  const out = {};
  for (const [name, args] of Object.entries(cases)) out[name] = { hq: hq(...args), page: await standalone(...args) };
  // "Did you mean" checks on each sureness edge and one above 0.5, after "check with me more often" raised the threshold
  const sureness = { ...feed, metrics: { ...feed.metrics, threshold: 0.7, heard: [0.05, 0.1, 0.2, 0.3, 0.4, 0.62].map((v, i) => [nowS - 600 + i * 60, v]) } };
  // a crash, as bug_watch_feed.py writes it from crash.log: no "ERROR" anywhere in it. Before it, each in its own
  // 15 minutes, a start and a phone drop: both logged at INFO, so the feed passes on the whole line as an EVENT
  const crash = { ...feed, events: [
    { at: nowS - 3300, kind: "EVENT", line: "2026-11-06 01:05:00,000 INFO  arvex.lifeline: ARVEX started (process 1, started by process 2)" },
    { at: nowS - 2400, kind: "EVENT", line: "2026-11-06 01:20:00,000 INFO  arvex.phone: Phone disconnected (0 open)" },
    { at: nowS - 600, kind: "CRASH", line: "ARVEX crashed (run started 06 Nov 01:50): Fatal Python error: Aborted" }] };
  out.paint = { live: paint(feed), empty: paint(cases.empty[0]), noFeed: paint(null), odd: paint(odd), sureness: paint(sureness),
    crash: paint(crash) };
  out.keep = keep(feed);
  process.stdout.write(JSON.stringify(out));
})();
