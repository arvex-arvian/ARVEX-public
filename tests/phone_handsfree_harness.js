// Drives the whole phone page in node for hands-free (#1970): the follow-up, the echo tail, the room-adaptive end of
// speech and the Screen Wake Lock. A fake DOM, WebSocket, AudioContext, mic and wake lock, and a clock that moves
// 100 ms with each block of sound (like tests/phone_page_harness.js, which covers the rest of the page).
// The scenarios are in tests/phone_handsfree_scenarios.js.
// usage: node phone_handsfree_harness.js <events.js> <phone.js's parts, in page order> <scenario>
// Prints JSON: each /api/voice request with the clock, the phone events sent, the error lines, the data-hf modes
// in order, the wake lock calls and the note under the switch.
"use strict";
const fs = require("fs");
const vm = require("vm");

const [eventsPath, ...pagePaths] = process.argv.slice(2);
const scenario = pagePaths.pop();
let clock = 1_000_000;
const settle = async () => { for (let i = 0; i < 5; i++) await new Promise((r) => setImmediate(r)); };
const any = new Proxy(function () {}, {
  get: (t, key) => (key === "then" || typeof key === "symbol" ? undefined : any),
  apply: () => any,
  construct: () => any,
});

const modes = [];
function makeEl(id) {
  const classes = new Set();
  const el = {
    id, hidden: false, textContent: "", value: "", disabled: false, style: { setProperty() {} }, listeners: {},
    classList: { toggle: (c, on) => (on ?? !classes.has(c) ? classes.add(c) : classes.delete(c)),
      add: (c) => classes.add(c), remove: (c) => classes.delete(c), contains: (c) => classes.has(c) },
    addEventListener(type, fn) { (el.listeners[type] ||= []).push(fn); },
    removeEventListener() {}, setAttribute() {}, getAttribute: () => null, focus() {}, blur() {}, appendChild() {},
    closest: () => null,
  };
  el.dataset = new Proxy({}, { set(t, k, v) { t[k] = v; if (k === "hf" && modes.at(-1) !== v) modes.push(v); return true; } });
  return el;
}
const els = new Proxy({}, { get: (t, id) => (t[id] ||= makeEl(id)) });
const docListeners = {};
const document = {
  body: makeEl("body"), visibilityState: "visible",
  getElementById: (id) => els[id],
  createElement: () => makeEl(),
  addEventListener(type, fn) { (docListeners[type] ||= []).push(fn); },
};
document.getElementById("pair").hidden = true;
const fire = (type, e = {}) => (docListeners[type] || []).forEach((fn) => fn(e));

const sockets = [];
const sent = [];
class FakeSocket {
  constructor() { this.readyState = 1; sockets.push(this); }
  send(text) { const msg = JSON.parse(text); if (msg.type === "phone_event") sent.push(msg); }
  close() {}
  hear(msg) { this.onmessage({ data: JSON.stringify(msg) }); }
}
FakeSocket.OPEN = 1;
const hear = (msg) => sockets.at(-1).hear(msg);

const sources = [];
let micNode = null;
class FakeAudio {
  constructor() { this.state = "running"; this.destination = {}; this.sampleRate = 48000; }
  createMediaStreamSource() { return { connect() {} }; }
  createScriptProcessor() { micNode = { connect() {}, disconnect() {}, onaudioprocess: null }; return micNode; }
  createAnalyser() { return { connect() {}, getByteTimeDomainData() {} }; }
  createBuffer() { return {}; }
  createGain() { return { gain: {}, connect() {} }; }
  createBufferSource() {
    const s = { connect() {}, start() {}, stop() {}, onended: null };
    sources.push(s);
    return s;
  }
  decodeAudioData(bytes, resolve) { resolve({}); }
  resume() { return Promise.resolve(); }
}
let mics = 0;
const track = { readyState: "live", addEventListener() {}, stop() {} };

// About 100 ms of sound at one level: the clock moves with it.
const block = (level) => {
  clock += 100;
  if (micNode && micNode.onaudioprocess) {
    micNode.onaudioprocess({ inputBuffer: { duration: 0.1, getChannelData: () => new Float32Array(4800).fill(level) } });
  }
};
const blocks = (n, level) => { for (let i = 0; i < n; i++) block(level); };

const voice = [];     // [url, clock] for each /api/voice request
const answers = [];   // bodies for /api/voice, in turn
let duringFetch = null;  // runs once while the next /api/voice request waits for its answer
async function fetchStub(url) {
  if (url.startsWith("/api/voice")) {
    voice.push([url, clock]);
    const body = answers.shift() || { ok: true, text: "" };
    if (duringFetch) { const run = duringFetch; duringFetch = null; await run(); }
    clock += 400;  // the PC's speech recognition
    return { ok: true, status: 200, json: async () => body };
  }
  return { ok: true, status: 200, arrayBuffer: async () => "bytes", json: async () => ({}) };
}

const lock = [];      // "request", "release" in order
let lockAnswer = "ok";
const wakeLock = {
  request() {
    lock.push("request");
    if (lockAnswer !== "ok") return Promise.reject(Object.assign(new Error("no"), { name: lockAnswer }));
    const l = { released: false, listeners: [], addEventListener(t, fn) { l.listeners.push(fn); },
      release() { lock.push("release"); l.released = true; l.listeners.forEach((fn) => fn()); return Promise.resolve(); } };
    return Promise.resolve(l);
  },
};

const store = { "arvex-phone-token": "tok", "arvex-phone-intro": "off" };
const context = {
  document, console, Promise, JSON, Math, Number, Object, Array, String, Error, Uint8Array, Float32Array, Set, Proxy,
  DataView, ArrayBuffer, Blob, URL, Event,
  Date: { now: () => clock },
  setTimeout: () => 0, clearTimeout() {}, setInterval: () => 0, clearInterval() {}, requestAnimationFrame() {},
  localStorage: { getItem: (k) => (k in store ? store[k] : null), setItem: (k, v) => { store[k] = v; },
    removeItem: (k) => { delete store[k]; } },
  location: { protocol: "https:", host: "phone.test", hash: "", pathname: "/" },
  history: { replaceState() {} },
  navigator: { mediaDevices: { getUserMedia: async () => { mics++; return { getAudioTracks: () => [track], getTracks: () => [track] }; } },
    clipboard: any, wakeLock },
  WebSocket: FakeSocket, AudioContext: FakeAudio, fetch: fetchStub,
  matchMedia: () => ({ matches: false }), isSecureContext: true,
  addEventListener() {}, dispatchEvent() {},
  ArvexDashboard: any, ArvexQuick: any, ArvexPreview: any, ArvexStarting: any, ArvexApprove: any,
};
context.window = context;
vm.createContext(context);

const errors = [];
const marks = {};
const P = () => context.ArvexPhone;
const scenarios = require("./phone_handsfree_scenarios.js");

async function main() {
  if (scenario === "off") store["arvex-phone-listen"] = "off";
  if (scenario === "lock-refused") lockAnswer = "NotAllowedError";
  vm.runInContext(fs.readFileSync(eventsPath, "utf-8"), context);
  for (const pagePath of pagePaths) vm.runInContext(fs.readFileSync(pagePath, "utf-8"), context);
  await settle();
  hear({ type: "pong" });
  hear({ type: "state", state: "idle", follow_up: scenario === "cough" ? 6 : 2 });
  P().startListening();
  await settle();
  const note = () => errors.push(els.error.hidden ? "" : els.error.textContent);
  await scenarios[scenario]({
    block, blocks, settle, hear, answers, els, fire, document, marks, sources, note,
    now: () => clock, duringFetch: (fn) => { duringFetch = fn; },
  });
  console.log(JSON.stringify({
    voice, errors, modes, lock, mics, marks, note: els["listen-note"].textContent, noteHidden: els["listen-note"].hidden,
    warn: els["listen-note"].classList.contains("warn"), saved: store["arvex-phone-listen"] ?? null,
    events: sent.map(({ event, reason, total_ms, reply_ms }) => [event, reason ?? null, total_ms ?? null, reply_ms ?? null]),
  }));
}
main().catch((err) => { console.error(err); process.exit(1); });
