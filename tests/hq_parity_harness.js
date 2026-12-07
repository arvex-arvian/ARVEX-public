// Renders each HQ tab the parity list names (docs/design/hq-parity.json) from one fixture of real-shaped feed files,
// and reads the refresh timers HQ's start code sets. Prints both as JSON. No network, no browser.
// Used by tests/test_hq_parity.py; usage: node hq_parity_harness.js <dashboard/hq folder> <fixture folder>
"use strict";
const fs = require("fs");
const path = require("path");
const vm = require("vm");
const { WATCH, RANGE, hqFiles } = require("./hq_files.js");

const [dir, fixtures] = process.argv.slice(2);
const read = name => fs.readFileSync(path.join(dir, name), "utf8");
const fixture = name => JSON.parse(fs.readFileSync(path.join(fixtures, name), "utf8"));
const DATA = fixture("data.json"), FEED = fixture("events.json"), HIST = fixture("history.json");
const NOW = Date.parse(DATA.generated_at) + 3 * 60e3;  // the page opens 3 minutes after the office data was written
class FixedDate extends Date {
  constructor(...a) { if (a.length) super(...a); else super(NOW); }
  static now() { return NOW; }
}

// A small page: an element made on first ask, by id or by selector, that keeps its innerHTML. html() puts each
// element's own content back where the markup names it, so a view reads in the order the page shows it.
const byId = {};
function element(id) {
  const kids = [], subs = {};
  const el = {
    id, _html: "", style: {}, dataset: {}, clientWidth: 640, clientHeight: 160, offsetWidth: 640, offsetHeight: 160,
    isConnected: true, offsetParent: {}, value: "", className: "",
    get innerHTML() { return this._html; },
    set innerHTML(h) { this._html = String(h); kids.length = 0; for (const k in subs) delete subs[k]; },
    insertAdjacentHTML(where, h) { this._html += String(h); },
    appendChild(c) { kids.push(c); return c; },
    querySelector(sel) { return subs[sel] || (subs[sel] = element(null)); },
    querySelectorAll: () => [], addEventListener() {}, removeEventListener() {}, setAttribute() {}, setPointerCapture() {},
    getBoundingClientRect: () => ({ left: 0, top: 0, width: 640, height: 160 }), getContext: () => null,
    classList: { add() {}, remove() {}, toggle() {}, contains: () => false },
    html() {
      let h = this._html.replace(/id="([^"]+)"([^>]*)><\/(\w+)>/g, (m, i, rest, tag) =>
        (byId[i] && byId[i] !== this ? 'id="' + i + '"' + rest + ">" + byId[i].html() + "</" + tag + ">" : m));
      for (const [sel, sub] of Object.entries(subs)) {
        const cls = sel.startsWith(".") ? sel.slice(1) : null;
        if (cls) h = h.replace('class="' + cls + '"></div>', 'class="' + cls + '">' + sub.html() + "</div>");
      }
      return h + kids.map(k => k.html()).join("");
    },
  };
  return el;
}
const document = { getElementById: id => byId[id] || (byId[id] = element(id)), createElement: () => element(null),
  body: element("body"), activeElement: null, hidden: false, addEventListener() {}, querySelectorAll: () => [] };

const ctx = vm.createContext({ HQ_NO_START: true, console, Date: FixedDate, URL, Number, Math, Set, Map, Object, Array, String, JSON,
  Promise, RegExp, document, innerWidth: 1280, innerHeight: 800, devicePixelRatio: 1, addEventListener() {},
  matchMedia: () => ({ matches: false }), requestAnimationFrame: () => 0, localStorage: { getItem: () => null, setItem() {} } });
ctx.globalThis = ctx;
const hqNames = hqFiles(dir).map(p => path.basename(p));  // hq-core.js, the tab files, hq.js (#1627)
[...RANGE, ...WATCH, ...hqNames].forEach(f => vm.runInContext(read(f), ctx, { filename: f }));
const ev = code => vm.runInContext(code, ctx);
Object.assign(ctx, { __d: DATA, __f: FEED, __h: HIST });
ev("DATA = __d; HIST = __h; failed = false; LIT = working(); feedTried = true; WF = __f;");

const views = {}, errors = [];
const view = (name, make) => { try { views[name] = make(); } catch (e) { errors.push(name + ": " + String(e && e.stack || e)); views[name] = ""; } };

// LIVE, as renderLive draws it: the ticket list goes into its box under the search
view("live", () => { const live = document.getElementById("v-live"); live.innerHTML = ev('liveReal(DATA, "All")');
  document.getElementById("q-tl").innerHTML = ev('qTicketsHTML(ticketRows(DATA), "All", "", false).html'); return live.html(); });
// CHARTS, as renderCharts draws it: the shared time range (hq-range.js) fills its root
view("charts", () => { const charts = document.getElementById("v-charts"); charts.innerHTML = ev("chartsHTML(DATA, HIST)");
  if (charts.innerHTML.includes('id="hr-root"')) ev('HQ_RANGE.render(document.getElementById("hr-root"), HIST)'); return charts.html(); });
view("earn", () => ev("earnHTML(DATA)"));
// WATCH: the HTML, then each chart painted on a canvas that records the text it draws, so a chart that says
// "No readings yet" says it in the view too
view("watch", () => {
  const html = ev("watchView(WF, null, Date.now())"), texts = {};
  const root = { innerHTML: "", querySelectorAll: () => [], querySelector(sel) {
    const id = sel.slice(1);
    if (!sel.startsWith("#") || !root.innerHTML.includes('<canvas id="' + id + '"')) return null;
    const said = texts[id] = texts[id] || [];
    const g = new Proxy({}, { get: (o, k) => (k in o ? o[k] : (...a) => {
      if (k === "fillText") said.push(String(a[0]));
      return k === "measureText" ? { width: String(a[0]).length * 6 } : k.startsWith("create") ? { addColorStop() {} } : undefined; }) });
    return { clientWidth: 320, clientHeight: 160, getContext: () => g };
  } };
  ctx.__root = root;
  ev("BugWatch.render(__root, WF, BugWatch.tickets(DATA, null), Date.now(), watchOpt())");
  return html.replace(/<canvas id="([^"]+)"><\/canvas>/g, (m, id) => '<canvas id="' + id + '">' + (texts[id] || []).join(" | ") + "</canvas>");
});

// how often each loader runs: every setInterval(fn, ms) in hq.js, with ms worked out in the loaded page. fn is a name,
// or an arrow that calls one (()=>loadFeeds(), ()=>{loadFeeds()}); ms may hold calls (Math.min(FEED.pollMs,1000)).
// A loader set up more than once keeps its fastest interval.
const args = (src, open) => {  // the top-level arguments of the call whose "(" is at src[open]
  const out = []; let depth = 0, from = open + 1;
  for (let i = open; i < src.length; i++) {
    const c = src[i];
    if ("([{".includes(c)) depth++;
    else if (")]}".includes(c) && --depth === 0) { out.push(src.slice(from, i).trim()); return out; }
    else if (c === "," && depth === 1) { out.push(src.slice(from, i).trim()); from = i + 1; }
  }
  return out;
};
const timers = {}, hqSrc = hqNames.map(read).join("\n");
for (const m of hqSrc.matchAll(/\bsetInterval\s*\(/g)) {
  const [fn = "", ms = ""] = args(hqSrc, m.index + m[0].length - 1);
  const name = /^[\w$.]+$/.test(fn) ? fn : (fn.match(/^\(\s*\)\s*=>\s*\{?\s*([\w$.]+)\s*\(/) || [])[1];
  if (!name) { errors.push("timer " + fn + ": can't tell which loader it runs"); continue; }
  try { const every = Number(ev("(" + ms + ")")); timers[name] = Math.min(timers[name] ?? Infinity, every); }
  catch (e) { errors.push("timer " + name + ": " + String(e)); }
}
// a loader that books its own next run, setTimeout(loadData, TOKENS.pollMs): same rate, same rule (plain names only)
for (const m of hqSrc.matchAll(/\bsetTimeout\s*\(\s*([\w$]+)\s*,/g)) {
  const ms = args(hqSrc, m.index + m[0].indexOf("("))[1] ?? "";
  try { const every = Number(ev("(" + ms + ")")); if (every > 0) timers[m[1]] = Math.min(timers[m[1]] ?? Infinity, every); } catch (e) { /* not a loader */ }
}

// LIVE's ticket filters and the charts' guard (#1233), each read the way the page uses it
const live = {};
const rowsOf = html => [...html.matchAll(/<b>#(\d+)<\/b>/g)].map(m => +m[1]);
try {
  ev("var __rows = ticketRows(DATA), __list = (f, q, n) => qTicketsHTML(__rows, f, q, n || 1000)");
  live.chips = ev("chipList(__rows, DATA.stages, 'All')");
  live.chipRows = Object.fromEntries(live.chips.map(([k]) => [k, rowsOf(ev("__list(" + JSON.stringify(k) + ", '')").html).length]));
  live.emptyStage = { off: ev("chipList(__rows, { ...DATA.stages, Held: 0 }, 'All')").map(c => c[0]),
    picked: ev("chipList(__rows, { ...DATA.stages, Held: 0 }, 'Held')").map(c => c[0]), list: ev("__list('Held', '')").html };
  live.search = Object.fromEntries(["ava", "BEN", "frontend", "bug", "#1503", "  phone ", "nobody-by-this-name"].map(q => [q, rowsOf(ev("__list('All', " + JSON.stringify(q) + ")").html)]));
  live.noMatch = ev("__list('All', 'nobody-by-this-name')").html;
  ev("var __many = Array.from({ length: 100 }, (_, i) => ({ n: i + 1, title: 't', stage: 'Waiting', find: '#' + (i + 1) }))");
  live.more = [5, 45, 85, 125].map(n => { const r = ev("qTicketsHTML(__many, 'All', '', " + n + ")"); return [rowsOf(r.html).length, r.more]; });
  // the chip, search and rows shown survive the 2-minute reload: renderLive again with a fresh copy of the data
  const shown = () => ({ rows: rowsOf(document.getElementById("q-tl").innerHTML), on: (document.getElementById("v-live").innerHTML.match(/class="chipb on" data-c="([^"]*)"/) || [])[1], search: document.getElementById("q-s").value });
  ev("qf = 'In review'; qq = 'ben'; qshown = TOKENS.liveFirst + TOKENS.liveStep; renderLive()");
  live.before = shown(); ev("DATA = JSON.parse(JSON.stringify(DATA)); renderLive()"); live.after = shown();
  // a history.json the time range can't draw: renderCharts doesn't throw and says the charts are unavailable
  ev("var __range = globalThis.HQ_RANGE; globalThis.HQ_RANGE = { render() { throw new Error('bad history'); } }");
  try { ev("renderCharts()"); live.badRange = document.getElementById("hr-root").innerHTML; }
  catch (e) { live.badRange = "threw: " + e; } finally { ev("globalThis.HQ_RANGE = __range"); }
  // the theme button: dark by default, saved in the browser when picked, anything odd is dark
  const saved = {}; ctx.localStorage = { getItem: k => saved[k] ?? null, setItem: (k, v) => { saved[k] = String(v); } };
  live.theme = { start: ev("THEME") };
  ev("setTheme('light', true)"); live.theme.light = [ev("THEME"), saved.hqTheme];
  ev("setTheme('purple', false)"); live.theme.odd = [ev("THEME"), saved.hqTheme];
} catch (e) { errors.push("live filters: " + String(e && e.stack || e)); }
process.stdout.write(JSON.stringify({ views, timers, errors, live }));
