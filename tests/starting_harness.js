// Drives web/phone/starting.js (#930) in node with a fake DOM, fake timers and a scripted starter.
// usage: node starting_harness.js <path to starting.js> <scenario>; prints what the page showed as JSON.
"use strict";
globalThis.window = globalThis;
require(process.argv[2]);
const scenario = process.argv[3];

class El { constructor() { this.hidden = true; this.textContent = ""; this.classes = new Set();
  this.classList = { toggle: (c, on) => { if (on) this.classes.add(c); else this.classes.delete(c); } }; } }
const els = {};
const $ = (id) => (els[id] ||= new El());

let clock = 0;
let timers = [];
let nextId = 1;
const asked = [];
let answer = () => ({ ok: true, status: 200, json: async () => ({ ok: true, status: "closed" }) });
let token = "tok";

const page = ArvexStarting.create({
  byId: $, getToken: () => token, now: () => clock,
  fetch: async (url, opts) => { asked.push({ url, auth: opts.headers.Authorization, method: opts.method || "GET" });
    const reply = answer(); if (reply instanceof Error) throw reply; return reply; },
  setTimeout: (fn, ms) => { const id = nextId++; timers.push({ id, fn, at: clock + ms }); return id; },
  clearTimeout: (id) => { timers = timers.filter((t) => t.id !== id); },
  makeAbort: () => null,
});

const settle = () => new Promise((r) => setImmediate(r));
async function wait(ms) {
  const end = clock + ms;
  await settle();  // answers already on their way arrive before time moves on
  for (;;) {
    timers.sort((a, b) => a.at - b.at);
    const due = timers[0];
    if (!due || due.at > end) break;
    timers.shift();
    clock = due.at;
    due.fn();
    await settle();
  }
  clock = end;
  await settle();
}
const says = (status) => () => ({ ok: true, status: 200, json: async () => ({ ok: true, status }) });
const view = () => ({ button: !$("start").hidden, line: $("starting").hidden ? "" : $("starting-text").textContent,
  stuck: $("starting").classes.has("stuck"), asks: asked.length, timers: timers.length });

(async () => {
  const out = {};
  if (scenario === "starting_then_online") {
    answer = says("starting");
    page.setOnline(false); await settle();
    out.first = view();
    await wait(10000);
    out.after10s = view();
    page.setOnline(false); await settle();  // another failed socket: no second poll loop
    out.asksBefore = asked.length; await wait(3000); out.asksAfter = asked.length;
    page.setOnline(true); await settle();
    out.online = view();
    await wait(20000);
    out.asksOnline = asked.length - out.asksAfter;  // polling stopped
    out.sent = asked[0];
  } else if (scenario === "closed") {
    answer = says("closed");
    page.setOnline(false); await settle();
    out.at3s = (await wait(3000), view());
    out.at5s = (await wait(2000), view());
  } else if (scenario === "running") {
    answer = says("running");
    page.setOnline(false); await wait(5000);
    out.at5s = view();
  } else if (scenario === "stuck") {
    answer = says("starting");
    page.setOnline(false); await wait(109000);
    out.at109s = view();
    await wait(6000);
    out.at115s = view();
    page.started(); answer = says("starting"); await settle();  // pressed Start again: a fresh 2 min
    out.afterStart = view();
  } else if (scenario === "died_while_loading") {
    // Started from the phone, then ARVEX died while loading: the starter says "starting" for its 2 min, then "closed".
    answer = says("starting");
    page.setOnline(false); await wait(119000);
    answer = says("closed"); await wait(6000);
    out.closed = view();
    answer = says("starting"); await wait(3000);  // opened again at the PC: a fresh 2 min
    out.startingAgain = view();
  } else if (scenario === "slow_start") {
    answer = says("starting");
    page.setOnline(false); await wait(112000);
    out.gaveUp = view();
    answer = says("running"); await wait(3000);  // up at last, before the phone's link is
    out.running = view();
  } else if (scenario === "gave_up_then_online") {
    answer = says("starting");
    page.setOnline(false); await wait(112000);
    page.setOnline(true); await settle();  // it came up after all: the link is back
    out.online = view();
  } else if (scenario === "starting_then_closed") {
    answer = says("starting");
    page.setOnline(false); await wait(100000);
    answer = says("closed"); await wait(3000);
    out.closed = view();
    answer = says("starting"); await wait(30000);  // the 2-min clock started over
    out.startingAgain = view();
  } else if (scenario === "unreachable") {
    answer = () => new Error("no starter");
    page.setOnline(false); await settle();
    out.at1s = (await wait(1000), view());
    out.at5s = (await wait(4000), view());
    out.stillAsking = asked.length > 1;
  } else if (scenario === "odd_answers") {
    const replies = [
      { ok: true, status: 200, json: async () => ({ ok: true, status: "<b>starting</b>" }) },
      { ok: true, status: 200, json: async () => { throw new SyntaxError("not json"); } },
      { ok: false, status: 500, json: async () => ({ ok: true, status: "starting" }) },
    ];
    answer = () => replies.shift() || says("closed")();
    page.setOnline(false); await settle();
    out.views = [view()];  // after each of the three answers
    for (let i = 0; i < 2; i += 1) { await wait(3000); out.views.push(view()); }
  } else if (scenario === "unpaired") {
    answer = () => ({ ok: false, status: 401, json: async () => ({ ok: false, error: "Pair this phone first" }) });
    page.setOnline(false); await wait(30000);
    out.offline30s = view();
    page.setOnline(false); await wait(30000);  // another failed socket in the same offline spell
    out.offline60s = view();
    page.setOnline(true); page.setOnline(false); await wait(30000);  // linked again, then lost again
    out.nextSpell = view();
    answer = says("starting");
    page.started(); await settle();  // a Start tap the starter took: it knows this token after all
    out.afterStart = view();
  } else if (scenario === "too_many_asks") {
    const tooMany = () => ({ ok: false, status: 429, json: async () => ({ ok: false, error: "Too many tries." }) });
    answer = tooMany;
    page.setOnline(false); await wait(5000);
    out.nothingHeard = view();
    answer = says("starting"); await wait(3000);
    answer = tooMany; await wait(9000);
    out.starting = view();
    answer = says("closed"); await wait(3000);
    answer = tooMany; await wait(6000);
    out.closed = view();
  } else if (scenario === "no_token") {
    token = null;
    answer = says("starting");
    page.setOnline(false); await wait(10000);
    out.view = view();
  }
  console.log(JSON.stringify(out));
})().catch((e) => { console.error("FAIL", e); process.exit(1); });
