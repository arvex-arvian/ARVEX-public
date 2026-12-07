// Drives web/phone/phone-actions.js (#2148) in node with a fake DOM, fake timers and a scripted /api/ask.
// usage: node phone_actions_harness.js <path to phone-actions.js>; prints what the page did as JSON.
"use strict";
globalThis.window = globalThis;
require(process.argv[2]);
const A = ArvexPhoneActions;

class El {
  constructor(tag) { this.tag = tag; this.style = {}; this.children = []; this.textContent = ""; }
  append(child) { this.children.push(child); }
  replaceChildren() { this.children = []; }
  get childElementCount() { return this.children.length; }
  addEventListener() {}
}
const doc = { createElement: (tag) => new El(tag), body: new El("body") };

let clock = 0;
let timers = [];
let nextId = 1;
let answer = null;
const asked = [];
const seen = { lines: [], errors: [], unpaired: [] };

const page = A.create({
  doc, getToken: () => "tok", now: () => clock,
  fetch: (url, opts) => {
    asked.push({ url, method: opts.method, auth: opts.headers.Authorization, body: JSON.parse(opts.body) });
    const reply = answer();
    if (reply === "hang") {
      return new Promise((_, reject) => opts.signal.addEventListener("abort", () => reject(new Error("aborted"))));
    }
    return reply instanceof Error ? Promise.reject(reply) : Promise.resolve(reply);
  },
  showLines: (user, reply) => seen.lines.push([user, reply]),
  showError: (note) => seen.errors.push(note),
  unpaired: (note) => seen.unpaired.push(note),
  setTimeout: (fn, ms) => { const id = nextId++; timers.push({ id, fn, at: clock + ms }); return id; },
  clearTimeout: (id) => { timers = timers.filter((t) => t.id !== id); },
});

const settle = () => new Promise((r) => setImmediate(r));
const json = (status, body) => () => ({ ok: status < 300, status, json: async () => body });
const text = (status) => () => ({ ok: status < 300, status, json: async () => { throw new SyntaxError("not JSON"); } });
const buttons = () => page.box.children.map((el) => ({ tag: el.tag, text: el.textContent, href: el.href || null }));

async function run(reply, words) {
  answer = reply;
  seen.lines = []; seen.errors = []; seen.unpaired = [];
  const done = page.ask(words);
  await settle();
  return { done, timers: () => timers.length };
}

(async () => {
  const out = {};
  out.links = [
    { kind: "message", to: "Mum", text: "I'm on my way & late?" },
    { kind: "message", to: "Mum", text: "hi", number: "+44 7700 900123" },  // a number the PC never sends for a text
    { kind: "call", to: "Mum", number: "+44 7700 900123" },
    { kind: "call", to: "Dad" },
    { kind: "directions", to: "King's Cross" },
    { kind: "open_app", app: "Spotify" },
    { kind: "open_app", app: "camera" },
    { kind: "open_app", app: "constructor" },
    { kind: "open_app", app: "javascript:alert(1)" },
    { kind: "timer", seconds: 60 },
    null,
  ].map((action) => A.link(action));

  out.routes = {
    question: page.wants("what's on my calendar this week"),
    text: page.wants("text Mum I'm on my way"),
    call: page.wants("Please call Dad"),
    open: page.wants("open spotify"),
    yesBefore: page.wants("yes"),
  };

  // A text read back: no actions, so the yes that follows goes the same way while the hold lasts.
  let r = await run(json(200, { reply: "Text Mum: I'm on my way. Send it?", actions: [] }), "text Mum I'm on my way");
  out.readBack = { answered: await r.done, lines: seen.lines, buttons: buttons(), timers: r.timers(),
    sent: asked.at(-1), yesNext: page.wants("yes"), questionNext: page.wants("what time is it") };
  clock += 61000;
  out.holdOver = page.wants("yes");
  clock -= 61000;
  r = await run(json(200, { reply: "Done.", actions: [{ kind: "message", to: "Mum", text: "I'm on my way" }] }), "yes");
  out.yes = { answered: await r.done, buttons: buttons(), afterYes: page.wants("thanks") };

  r = await run(json(200, { reply: "Opening Spotify.", actions: [{ kind: "open_app", app: "Spotify" }] }), "open spotify");
  out.opened = { answered: await r.done, buttons: buttons(), next: page.wants("what's the weather") };

  r = await run(text(401), "text Mum hi");
  out.unpaired = { answered: await r.done, lines: seen.lines, errors: seen.errors, unpaired: seen.unpaired };

  r = await run(text(200), "text Mum hi");  // the starter's HTML page while ARVEX is stopped
  out.stopped = { answered: await r.done, lines: seen.lines, errors: seen.errors };

  r = await run(text(400), "text Mum hi");
  out.badRequest = { answered: await r.done, lines: seen.lines, errors: seen.errors };

  r = await run(json(409, { reply: "I'm still on the last one.", actions: [] }), "text Mum hi");
  out.busy = { answered: await r.done, lines: seen.lines, errors: seen.errors, next: page.wants("yes") };

  r = await run(json(504, { reply: "That took too long.", actions: [] }), "call Dad");
  out.timedOut = { answered: await r.done, lines: seen.lines, errors: seen.errors };

  r = await run(() => new TypeError("Failed to fetch"), "call Dad");
  out.offline = { answered: await r.done, errors: seen.errors, timers: r.timers() };

  r = await run(() => "hang", "call Dad");
  out.hangBefore = { timers: r.timers(), errors: [...seen.errors] };
  timers.sort((a, b) => a.at - b.at);
  out.hangAt = timers[0].at - clock;
  const due = timers.shift();
  due.fn();
  await settle();
  out.hang = { answered: await r.done, errors: seen.errors, buttons: buttons(), timers: r.timers() };

  process.stdout.write(JSON.stringify(out));
})();
