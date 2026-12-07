// Drives web/phone/stopped.js (#1579) in node with a fake DOM, fake timers and a scripted starter.
// usage: node stopped_harness.js <path to stopped.js> <scenario>; prints what the page showed as JSON.
"use strict";
globalThis.window = globalThis;
require(process.argv[2]);
const scenario = process.argv[3];

class El { constructor() { this.hidden = true; this.textContent = ""; } }
const els = {};
const $ = (id) => (els[id] ||= new El());

let clock = 100000;
let timers = [];
let nextId = 1;
const asked = [];
let status = () => ({ code: 200, body: { ok: true, status: "closed" } });
let startReply = () => ({ code: 200, body: { ok: true, started: true } });
let home = () => ({ ok: false, status: 503, stopped: true });  // what GET / gives: the stopped page
let token = "tok";
let reloads = 0;
let lastReload = null;

const json = (reply) => ({ ok: reply.code === 200, status: reply.code, json: async () => reply.body });
const page = ArvexStopped.create({
  byId: $, getToken: () => token, now: () => clock,
  fetch: async (url, opts) => {
    asked.push({ url, method: opts.method || "GET", auth: opts.headers ? opts.headers.Authorization : undefined });
    if (url === "/") {
      const h = home();
      return { ok: h.ok, status: h.status, headers: { get: (name) => (name === "X-Arvex-Stopped" && h.stopped ? "1" : null) } };
    }
    const reply = url.endsWith("/start") ? startReply() : status();
    if (reply instanceof Error) throw reply;
    return json(reply);
  },
  setTimeout: (fn, ms) => { const id = nextId++; timers.push({ id, fn, at: clock + ms }); return id; },
  clearTimeout: (id) => { timers = timers.filter((t) => t.id !== id); },
  reload: () => { reloads += 1; },
  lastReload: () => lastReload,
  markReload: (at) => { lastReload = String(at); },
  makeAbort: () => null,
});

const settle = async () => { for (let i = 0; i < 5; i++) await new Promise((r) => setImmediate(r)); };
async function wait(ms) {
  const end = clock + ms;
  await settle();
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
const says = (s) => () => ({ code: 200, body: { ok: true, status: s } });
const view = () => ({ button: !$("start").hidden, pair: !$("pair").hidden,
  state: $("state").hidden ? "" : $("state").textContent, note: $("note").hidden ? "" : $("note").textContent,
  asks: asked.length, reloads });

(async () => {
  const out = {};
  if (scenario === "no_token") {
    token = null;
    page.begin();
    await wait(10000);
    out.view = view();
    await page.start();
    out.afterTap = view();
  } else if (scenario === "start_then_running") {
    page.begin();
    await wait(100);
    out.closed = view();
    await page.start();
    await wait(100);
    out.sent = asked.find((a) => a.url === "/starter/api/start");
    status = says("starting");
    await wait(3000);
    out.starting = view();
    status = says("running");
    home = () => ({ ok: true, status: 200, stopped: false });
    await wait(3000);
    out.running = view();
    await wait(3000);
    out.later = view();  // the real page reloads away; here nothing more reloads within 5 s
  } else if (scenario === "running_but_slash_still_stopped") {
    status = says("running");
    page.begin();
    await wait(30000);
    out.view = view();
  } else if (scenario === "unpaired") {
    status = () => ({ code: 401, body: { ok: false } });
    page.begin();
    await wait(100);
    const before = asked.length;
    await wait(30000);
    out.view = view();
    out.asksAfter = asked.length - before;
  } else if (scenario === "start_refused") {
    page.begin();
    await wait(100);
    startReply = () => ({ code: 401, body: { ok: false, error: "Pair this phone first" } });
    await page.start();
    out.view = view();
  } else if (scenario === "start_failed") {
    page.begin();
    await wait(100);
    startReply = () => ({ code: 500, body: { ok: false, error: "The PC couldn't start ARVEX." } });
    await page.start();
    await wait(100);
    out.view = view();
  } else if (scenario === "no_starter") {
    status = () => new Error("offline");
    page.begin();
    await wait(100);
    out.view = view();
  }
  process.stdout.write(JSON.stringify(out));
})();
