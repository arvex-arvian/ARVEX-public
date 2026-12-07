// JOBS tab (#1367): the 2-second log refresh with the list on its 4, and the full-screen log panel, on a fake page with
// a fake timer and fake fetch. Prints what happened as JSON. Used by tests/test_hq_jobs_live.py; usage:
// node hq_jobs_live_harness.js <dashboard/hq folder>
"use strict";
const fs = require("fs");
const vm = require("vm");
const { hqFiles } = require("./hq_files.js");

const els = {}, docL = {};
const el = (id) => els[id] || (els[id] = {
  id, hidden: false, dataset: {}, attrs: {}, textContent: "", innerHTML: "", scrollTop: 0, clientHeight: 200, onclick: null,
  classList: { s: new Set(), toggle(c, on) { on ? this.s.add(c) : this.s.delete(c); }, contains(c) { return this.s.has(c); } },
  get scrollHeight() { return Math.max(this.clientHeight, 20 * (this.textContent ? this.textContent.split("\n").length : 0)); },
  setAttribute(k, v) { this.attrs[k] = String(v); }, focus() { doc.activeElement = this; }, querySelector: () => null, scrollIntoView() {} });
const doc = { getElementById: el, activeElement: null, hidden: false, addEventListener(t, f) { (docL[t] = docL[t] || []).push(f); } };
const timers = [], reads = { list: 0, log: 0 };
let logDone = false, logLines = ["one"];
const job = { id: 41, state: "running", kind: "PR", number: 1309, job: "fix", workflow: "office-revise", runner: "PC", minutes: 3 };
const ctx = vm.createContext({ HQ_NO_START: true, console, Date, URL, Number, Math, Set, Map, Object, Array, String, JSON, Promise,
  AbortController, document: doc, matchMedia: () => ({ matches: true }),
  setTimeout: (fn, ms) => { timers.push(ms); return timers.length; }, clearTimeout: () => {},
  fetch: async (u) => {
    const log = String(u).endsWith("/log");
    reads[log ? "log" : "list"] += 1;
    return { ok: true, json: async () => (log ? { ok: true, lines: logLines.slice(), started: true, done: logDone }
      : { ok: true, running: [job], waiting: [], counts: { running: 1, waiting: 0 } }) };
  } });
ctx.globalThis = ctx;
for (const file of hqFiles(process.argv[2])) vm.runInContext(fs.readFileSync(file, "utf8"), ctx);
const ev = (code) => vm.runInContext(code, ctx);
const settle = () => new Promise((r) => setImmediate(r));
const key = (k, shiftKey = false) => { let prevented = false; (docL.keydown || []).forEach((f) => f({ key: k, shiftKey, preventDefault() { prevented = true; } })); return prevented; };
const out = {};

(async () => {
  ev("jobsInit()");
  out.markup = el("v-jobs").innerHTML;
  out.openBeforePick = el("jb-open").hidden; // nothing to expand yet
  // Refresh: the list alone every 4 s; with a log open the log every 2 s and the list every other tick
  ev("JOBS.on = true");
  await ev("jobsTick()");
  out.noLog = { timer: timers[timers.length - 1], ...reads };
  ev("jobsPick(41)");
  await settle();
  out.picked = { timer: timers[timers.length - 1], ...reads };
  out.ticks = [];
  for (let n = 0; n < 4; n++) {
    await ev("jobsTick()");
    out.ticks.push({ timer: timers[timers.length - 1], ...reads });
  }
  logDone = true;
  await ev("jobsTick()");
  await ev("jobsTick()");
  out.ended = { timer: timers[timers.length - 1], ...reads, ended: ev("JOBS.ended") };
  // Full screen: Expand, live lines while expanded (at the bottom: stay there; scrolled up: stay put), Esc, Close
  const pre = el("jb-lines"), panel = el("jb-log"), open = el("jb-open"), close = el("jb-close");
  const state = () => ({ full: ev("JOBS.full"), cls: panel.classList.contains("jb-full"), view: el("v-jobs").classList.contains("jb-on"), openHidden: open.hidden,
    closeHidden: close.hidden, expanded: open.attrs["aria-expanded"], focus: doc.activeElement && doc.activeElement.id, top: pre.scrollTop });
  Object.assign(ev("JOBS"), { pick: 41, ended: false, log: { lines: Array.from({ length: 30 }, (_, i) => "l" + i), started: true } });
  ev("jobsRenderLog()");
  pre.scrollTop = pre.scrollHeight - pre.clientHeight;
  out.escClosed = key("Escape");
  open.onclick();
  out.opened = state();
  ev("JOBS.log.lines.push('new 1'); jobsRenderLog()");
  out.liveAtBottom = { top: pre.scrollTop, height: pre.scrollHeight };
  // Tab and Shift+Tab stay inside the full-screen panel: Close and the lines
  out.tabs = [false, false, true, true].map((shift) => [key("Tab", shift), doc.activeElement.id]);
  pre.scrollTop = 100;
  ev("JOBS.log.lines.push('new 2'); jobsRenderLog()");
  out.liveScrolledUp = pre.scrollTop;
  ev("JOBS.pick = null; jobsPick(41)");
  out.noJumpWhenFull = ev("JOBS.jump");
  out.otherKey = key("a") || ev("JOBS.full") !== true;
  out.escOpen = key("Escape");
  out.afterEsc = state();
  open.onclick();
  close.onclick();
  out.afterClose = state();
  out.tabWhenShut = key("Tab"); // the page's own Tab order again
  open.onclick();
  doc.activeElement = null;
  ev("jobsStop()");
  out.afterStop = state();
  console.log(JSON.stringify(out));
})();
