// Runs dashboard/hq/hq-gestures.js and then hq-hand.js in node on a tiny fake page (no camera, no MediaPipe) and
// prints what each scenario did, as JSON. Used by tests/test_hq_hand.py (#1216).
// usage: node hand_glue_harness.js <hq-gestures.js> <hq-hand.js>
"use strict";
const fs = require("fs");
const vm = require("vm");
const { hand } = require("./hand_shapes.js");

const [GESTURES, HAND] = process.argv.slice(2).map((f) => fs.readFileSync(f, "utf8"));
const flush = async () => { for (let i = 0; i < 5; i++) await new Promise((r) => setImmediate(r)); };
// pointer mode: an open hand with the index tip at the cursor, or thumb on the index tip (a pinch)
const point = (cx, cy, pinch) => { const p = hand("open", cx, cy); if (pinch) p[4] = { x: p[8].x + 0.01, y: p[8].y }; return p; };
const fakeTracker = (name) => ({ name, next: null, closed: 0,
  detectForVideo() { return { landmarks: this.next ? [this.next] : [] }; }, close() { this.closed++; } });

// one fresh page: every event a page element gets and every tab hook call goes into `log`
function page() {
  const log = [], errors = [], body = [], rafQ = [];
  let clock = 1000;
  const el = (tag) => ({ tag, id: tag, style: {}, hidden: false, attrs: {}, L: {}, textContent: "",
    classList: { s: new Set(), add(...c) { c.forEach((x) => this.s.add(x)); }, remove(...c) { c.forEach((x) => this.s.delete(x)); },
      contains(c) { return this.s.has(c); } },
    setAttribute(k, v) { this.attrs[k] = String(v); }, addEventListener(t, f) { (this.L[t] = this.L[t] || []).push(f); },
    dispatchEvent(ev) { log.push(this.id + ":" + ev.type); return true; } });
  const ring = Object.assign(el("div"), { id: "ring" });  // whatever sits under the cursor
  const tab = (name) => ({ isOn: false, opened: false, on() { return this.isOn; }, isOpen() { return this.opened; },
    step(d) { log.push(name + ":step" + d); }, pick(v) { log.push(name + ":pick(" + v + ")"); },
    open() { this.opened = true; log.push(name + ":open"); }, close() { this.opened = false; log.push(name + ":close"); } });
  class Ev { constructor(type, init) { Object.assign(this, init); this.type = type; } }
  const stream = { stopped: 0, getTracks() { return [{ stop: () => { stream.stopped++; } }]; } };
  const ctx = vm.createContext({
    Math, Object, Array, String, JSON, Promise, console, PointerEvent: Ev, MouseEvent: Ev,
    innerWidth: 1000, innerHeight: 800, location: { protocol: "https:" },
    performance: { now: () => clock }, setTimeout: () => 0, clearTimeout() {},
    requestAnimationFrame: (f) => rafQ.push(f), cancelAnimationFrame: () => { rafQ.length = 0; },
    navigator: { mediaDevices: { getUserMedia: async () => stream } },
    document: { hidden: false, head: { append() {} }, body: { append: (...k) => body.push(...k) }, addEventListener() {},
      elementFromPoint: () => ring,
      createElement: (tag) => tag === "video"
        ? Object.assign(el(tag), { readyState: 4, videoWidth: 480, videoHeight: 480, play: async () => {} }) : el(tag) },
    HQ_CARDS: tab("CARDS"), HQ_MAP: tab("MAP"),
  });
  ctx.window = ctx.globalThis = ctx;
  vm.runInContext(GESTURES, ctx);
  vm.runInContext(HAND, ctx);
  const H = ctx.__hqHand, btn = body.find((e) => e.className === "hqh-btn"), dot = body.find((e) => e.className === "hqh-dot");
  const tip = body.find((e) => e.className === "hqh-tip");
  const tap = () => btn.L.click.forEach((f) => f());
  // one animation frame: the fake tracker "sees" p (null = no hand) and hq-hand.js's own loop runs
  const tick = (t, p) => { t.next = p; clock += 33; const q = rafQ.splice(0); q.forEach((f) => { try { f(); } catch (e) { errors.push(String(e)); } }); };
  const play = (t, frames) => frames.forEach((p) => tick(t, p));
  const startWith = async (t) => { H.useLoader(async () => t); tap(); await flush(); };
  const count = (s) => log.filter((x) => x === s).length;
  const report = (extra) => ({ log: log.slice(), errors, on: H.state().on, pinch: dot.classList.contains("pinch"),
    clicks: log.filter((x) => x.endsWith(":click")).length, tip: tip.textContent, ...extra });
  return { ctx, H, log, tap, tick, play, startWith, count, report, stream, rafQ };
}
const n = (k, f) => Array.from({ length: k }, (_, i) => f(i));

async function main() {
  const r = {};

  // a quick pinch (thumb meets index, lets go) taps the element under the dot exactly once
  { const P = page(), t = fakeTracker("t"); await P.startWith(t);
    P.play(t, [...n(3, () => point(0.5, 0.4)), ...n(3, () => point(0.5, 0.4, true)), ...n(3, () => point(0.5, 0.4))]);
    r.quickPinch = P.report({ downs: P.count("ring:pointerdown"), ups: P.count("ring:pointerup") }); }

  // pinch, hold and move: pointer drag events with the button down, then a drop, never a click
  { const P = page(), t = fakeTracker("t"); await P.startWith(t);
    P.play(t, [...n(2, () => point(0.5, 0.4)), ...n(2, () => point(0.5, 0.4, true))]);
    P.play(t, n(8, (i) => point(0.5 - i * 0.03, 0.4, true)));
    const dragging = P.H.state().dragging;
    P.play(t, n(2, () => point(0.29, 0.4)));
    r.pinchDrag = P.report({ dragging, moves: P.count("ring:pointermove"), ups: P.count("ring:pointerup") }); }

  // the hand leaves the camera mid-pinch: pointercancel, no click
  { const P = page(), t = fakeTracker("t"); await P.startWith(t);
    P.play(t, [...n(2, () => point(0.5, 0.4)), ...n(2, () => point(0.5, 0.4, true)), null, null]);
    r.handLostMidPinch = P.report({ cancels: P.count("ring:pointercancel"), pinched: P.H.state().pinched }); }

  // a pointer pinch is held when CARDS opens: the pinch is cancelled, nothing is clicked
  { const P = page(), t = fakeTracker("t"); await P.startWith(t);
    P.play(t, [...n(2, () => point(0.5, 0.4)), ...n(2, () => point(0.5, 0.4, true))]);
    P.ctx.HQ_CARDS.isOn = true; P.play(t, n(3, () => point(0.5, 0.4, true)));
    r.pinchThenCards = P.report({ cancels: P.count("ring:pointercancel"), pinched: P.H.state().pinched }); }

  // CARDS item picked with a five-finger pinch, then the tab switches to MAP: CARDS lets go, nothing is clicked
  { const P = page(), t = fakeTracker("t"); P.ctx.HQ_CARDS.isOn = true; await P.startWith(t);
    P.play(t, [...n(3, () => hand("open", 0.5, 0.5)), ...n(6, () => hand("bunch", 0.5, 0.5))]);
    const picked = P.count("CARDS:pick(true)");
    P.ctx.HQ_CARDS.isOn = false; P.ctx.HQ_MAP.isOn = true; P.play(t, n(3, () => hand("bunch", 0.5, 0.5)));
    r.cardsToMap = P.report({ picked, released: P.count("CARDS:pick(false)"), mapPicked: P.count("MAP:pick(true)"),
      itemsIsMap: P.H.state().itemsIn === P.ctx.HQ_MAP }); }

  // picked on CARDS, then a tab without hand items (TICKETS, ...): CARDS lets go, the glow goes, nothing is clicked
  { const P = page(), t = fakeTracker("t"); P.ctx.HQ_CARDS.isOn = true; await P.startWith(t);
    P.play(t, [...n(3, () => hand("open", 0.5, 0.5)), ...n(6, () => hand("bunch", 0.5, 0.5))]);
    const glowWhilePicked = P.report().pinch;
    P.ctx.HQ_CARDS.isOn = false; P.play(t, n(3, () => hand("bunch", 0.5, 0.5)));  // still pinched on the new tab
    const held = P.report({ released: P.count("CARDS:pick(false)"), itemsIn: P.H.state().itemsIn });
    P.play(t, n(3, () => point(0.5, 0.4)));  // the hand opens: no tap from the old pinch
    const afterOpen = P.report();
    P.play(t, [...n(2, () => point(0.5, 0.4, true)), ...n(2, () => point(0.5, 0.4))]);  // a new quick pinch taps as usual
    r.cardsToOtherTab = { ...held, glowWhilePicked, downsWhileHeld: held.log.filter((x) => x === "ring:pointerdown").length,
      clicksAfterOpen: afterOpen.clicks, clicksAfterNewPinch: P.report().clicks }; }

  // picked on CARDS, tab switched with the pinch held, then the hand leaves the camera and comes back pinched:
  // still no tap until the hand has opened once
  { const P = page(), t = fakeTracker("t"); P.ctx.HQ_CARDS.isOn = true; await P.startWith(t);
    P.play(t, [...n(3, () => hand("open", 0.5, 0.5)), ...n(6, () => hand("bunch", 0.5, 0.5))]);
    P.ctx.HQ_CARDS.isOn = false; P.play(t, [...n(2, () => hand("bunch", 0.5, 0.5)), ...n(3, () => null)]);
    P.play(t, [...n(3, () => point(0.5, 0.4, true)), ...n(2, () => point(0.5, 0.4))]);  // back, pinched, then opens
    const back = P.report({ downs: P.count("ring:pointerdown") });
    P.play(t, [...n(2, () => point(0.5, 0.4, true)), ...n(2, () => point(0.5, 0.4))]);  // a fresh pinch taps
    r.cardsLeftThenHandLost = { ...back, clicksAfterNewPinch: P.report().clicks }; }

  // Hand turned off while a CARDS item is picked: the glow goes, CARDS lets go, the camera and the tracker are freed
  { const P = page(), t = fakeTracker("t"); P.ctx.HQ_CARDS.isOn = true; await P.startWith(t);
    P.play(t, [...n(3, () => hand("open", 0.5, 0.5)), ...n(6, () => hand("bunch", 0.5, 0.5))]);
    const glowBefore = P.report().pinch;
    P.tap();
    r.stopWhilePicked = P.report({ glowBefore, released: P.count("CARDS:pick(false)"), closed: t.closed,
      tracker: P.H.state().tracker, cameraStopped: P.stream.stopped, framesLeft: P.rafQ.length }); }

  // MAP: pick a group, burst open its drawer, then the hand leaves: the drawer stays open and nothing throws
  { const P = page(), t = fakeTracker("t"); P.ctx.HQ_MAP.isOn = true; await P.startWith(t);
    P.play(t, [...n(3, () => hand("open", 0.5, 0.5)), ...n(10, () => hand("bunch", 0.5, 0.5)), ...n(5, () => hand("open", 0.5, 0.5))]);
    const openedDrawer = P.count("MAP:open");
    P.play(t, n(150, () => null));
    r.mapDrawerHandLeaves = P.report({ openedDrawer, closes: P.count("MAP:close"), drawerOpen: P.ctx.HQ_MAP.isOpen() }); }

  // stale load: Hand turned off while the model loads; the tracker that arrives late is closed, never kept
  { const P = page(), t = fakeTracker("late"); let done;
    P.H.useLoader(() => new Promise((res) => { done = res; }));
    P.tap(); await flush();
    const loading = typeof done === "function";
    P.tap(); done(t); await flush();
    r.staleAfterOff = P.report({ loading, closed: t.closed, tracker: P.H.state().tracker, framesLeft: P.rafQ.length }); }

  // stale load: tapped off and on again quickly; the first tracker arrives last and is closed, the second is kept
  { const P = page(), a = fakeTracker("a"), b = fakeTracker("b"); const done = [];
    P.H.useLoader(() => new Promise((res) => { done.push(res); }));
    P.tap(); await flush(); P.tap(); P.tap(); await flush();
    done[1](b); await flush(); done[0](a); await flush();
    const kept = P.H.state().tracker;
    r.staleTappedTwice = P.report({ loads: done.length, closedA: a.closed, closedB: b.closed, kept: kept && kept.name }); }

  // the model can't load: Hand says so and turns itself off
  { const P = page(); P.H.useLoader(async () => { throw new Error("blocked"); }); P.tap(); await flush();
    r.loadFails = P.report({ tracker: P.H.state().tracker }); }

  console.log(JSON.stringify(r));
}
main().catch((e) => { console.error(e && e.stack || e); process.exit(1); });
