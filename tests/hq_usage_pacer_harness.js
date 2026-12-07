// The USAGE tab's pacer card (#2289) in node, no page: prints what usageHTML shows for each case as JSON.
// Used by tests/test_hq_usage_pacer.py; usage: node hq_usage_pacer_harness.js <dashboard/hq dir>
"use strict";
const fs = require("fs");
const path = require("path");
const vm = require("vm");
const { WATCH, hqFiles } = require("./hq_files.js");

const ctx = vm.createContext({ HQ_NO_START: true, console, Date, URL, Number, Math, Set, Map, Object, Array, String, JSON, Promise });
ctx.globalThis = ctx;
for (const f of WATCH) vm.runInContext(fs.readFileSync(path.join(process.argv[2], f), "utf8"), ctx);
for (const file of hqFiles(process.argv[2])) vm.runInContext(fs.readFileSync(file, "utf8"), ctx);

const nowMs = Date.parse("2026-12-03T01:00:00Z");  // Thu 3 Dec, noon Melbourne
const on = { on: true, reading_pct: 35.5, target_pct: 40.1, gap: -4.6, source: "plan", read_at: "2026-12-03T11:11+11:00",
  reset_at: "2026-12-07T10:00+11:00", end_pct: 98, anchor: { at: "2026-12-02T00:00+11:00", pct: 18 }, step: 0, note: "" };
const off = { ...on, on: false, reading_pct: null, gap: null, note: "pacer off: no real reading since 03 Dec 09:59" };
const cases = {
  on, off, ahead: { ...on, gap: 2.5 },
  missing: null,
  hostile: { ...off, note: "<img src=x onerror=alert(1)>", reset_at: "<b>", anchor: { at: "<i>", pct: "<u>" }, step: "<s>" },
  hostileOn: { ...on, source: "<img src=x>", read_at: "<script>", target_pct: "<b>" },
  odd: { ...on, reading_pct: "35", gap: NaN },
  step2: { ...on, step: 2, held_by: null }, step3: { ...on, step: 3, held_by: null }, held: { ...on, step: 1, held_by: "disk watch" },
  noStep: { ...on, step: null }, oddGuard: { ...on, step: 1, held_by: "<img src=x>" },
};
const out = {};
for (const [name, pacer] of Object.entries(cases)) {
  ctx.__u = { pools: {}, pacer };
  out[name] = vm.runInContext("usageHTML(__u, " + nowMs + ")", ctx);
}
out.noBlock = vm.runInContext("usageHTML(null, " + nowMs + ")", ctx);
process.stdout.write(JSON.stringify(out));
