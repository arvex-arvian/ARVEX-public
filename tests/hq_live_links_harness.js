// Loads hq-core.js and LIVE's jump-link and bar-tip files (#1125) in node with a small fake page, and prints what they
// do as JSON. Used by tests/test_hq_live_links.py; usage: node hq_live_links_harness.js <dashboard/hq folder>
"use strict";
const fs = require("fs");
const path = require("path");
const vm = require("vm");

const dir = process.argv[2];
const byId = {}, scrolled = [], listeners = {};
const element = (id) => ({ id, style: {}, dataset: {}, className: "", textContent: "", offsetWidth: 80, offsetHeight: 20,
  scrollIntoView(opts) { scrolled.push([id, opts && opts.block]); }, setAttribute() {} });
const document = {
  getElementById: (id) => byId[id] || null,
  createElement: () => element(null),
  body: { appendChild(el) { byId.__tip = el; } },
  addEventListener: (name, fn) => { (listeners[name] = listeners[name] || []).push(fn); },
};
const ctx = vm.createContext({ console, Date, Number, Math, Set, Map, Object, Array, String, JSON, RegExp, URL, document,
  innerWidth: 400, innerHeight: 300, localStorage: { getItem: () => null, setItem() {} } });
ctx.globalThis = ctx;
["hq-core.js", "hq-live-links.js", "hq-live-tips.js", "hq-live.js"].forEach((f) =>
  vm.runInContext(fs.readFileSync(path.join(dir, f), "utf8"), ctx, { filename: f }));
const ev = (code) => vm.runInContext(code, ctx);

const out = {};
out.sections = ev("LIVE_SECTIONS.map(s => s[0])");
out.links = ev("liveJumpLinks()");
out.anchor = ev('liveAnchor("problems")');
out.section = ["#live-problems", "live-now", "#LIVE-Prs", "#live", "#live-", "#live-weather", "#live-problems<x>",
  "#map", "", null, "#live-problems/extra"].map((h) => [h, ev("liveSection(" + JSON.stringify(h) + ")"), ev("liveTab(" + JSON.stringify(h) + ")")]);
out.tabsTaken = ev("LIVE_SECTIONS.map(s => 'live-' + s[0]).filter(h => tabFromHash('#' + h))");

// the address names a section before the real data: it waits, then goes there once, and later reloads never move it
ev("DATA = null");
ev('liveJumpTo("#live-problems")');
out.beforeData = { scrolled: scrolled.slice(), want: ev("liveJumpWant") };
byId["live-problems"] = element("live-problems");
ev("DATA = { tickets: [], prs: [] }; liveJumpTo()");
out.afterData = { scrolled: scrolled.slice(), want: ev("liveJumpWant") };
ev("liveJumpTo()");
out.reloadAgain = scrolled.length;
ev('liveJumpTo("#map")');
out.otherHash = [scrolled.length, ev("liveJumpWant")];

// bars: the exact number in data-tip, every text escaped, bad numbers drawn as 0
out.bars = ev(`liveBars("Merged per day", "last 2 days", [{ v: 52, lab: "4", tip: "Wed 4: 52 PRs merged" },
  { v: "x", lab: "<b>5</b>", tip: '"><img src=x onerror=alert(1)>' }], "#9be28b")`);

// the spend tiles' money, to the cent
out.cents = ev('[cents(272.5), cents(1234.567), cents(0.004), cents(undefined), cents("x")]');

// the one tip box: shown at a tap on a bar, kept in the window, hidden by a tap elsewhere
const root = { contains: (el) => el && el.inLive === true, addEventListener: (name, fn) => { (listeners["root:" + name] = listeners["root:" + name] || []).push(fn); } };
ctx.__root = root;
ev("liveTipsInit(__root)");
const bar = { inLive: true, dataset: { tip: "Wed 4: 52 PRs merged" } };
bar.closest = () => bar;
const outside = { closest: () => null };
const fire = (name, e) => (listeners[name] || []).forEach((fn) => fn(e));
fire("pointerdown", { target: bar, clientX: 390, clientY: 5, pointerType: "touch" });
const tip = byId.__tip;
out.tap = { text: tip.textContent, display: tip.style.display, left: tip.style.left, top: tip.style.top, cls: tip.className };
fire("root:pointerleave", { pointerType: "touch" });
out.afterTouchLeave = tip.style.display;
fire("pointerdown", { target: outside, clientX: 10, clientY: 10, pointerType: "touch" });
out.tapElsewhere = tip.style.display;
fire("root:pointermove", { target: bar, clientX: 50, clientY: 100, pointerType: "mouse" });
out.hover = [tip.textContent, tip.style.display];
fire("root:pointerleave", { pointerType: "mouse" });
out.mouseLeave = tip.style.display;
// a bar outside LIVE (another tab's data-tip) never opens LIVE's box
fire("pointerdown", { target: { inLive: false, dataset: { tip: "other" }, closest() { return this; } }, clientX: 1, clientY: 1 });
out.otherTab = tip.style.display;

console.log(JSON.stringify(out));
