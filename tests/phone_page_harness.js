// Drives the whole phone page, web/phone/phone.js, in node with a fake DOM, WebSocket and AudioContext (#1099).
// usage: node phone_page_harness.js <path to events.js or "none"> <phone.js's parts, in page order> <scenario>
// The parts are web/phone/phone-*.js and phone.js last (phone_parts() in tests/web_files.py, #1860).
// "start" also runs the real web/phone/starting.js; the other scenarios stub it.
// Prints the phone_event messages the page sent over its sockets (and how many sockets it made) as JSON.
"use strict";
const fs = require("fs");
const path = require("path");
const vm = require("vm");

const [eventsPath, ...pagePaths] = process.argv.slice(2);
const scenario = pagePaths.pop();
let clock = 1000;
const settle = () => new Promise((r) => setImmediate(r));

// Anything the page only hands to its other parts (dashboard, quick actions, preview, starter): calls do nothing.
const any = new Proxy(function () {}, {
  get: (t, key) => (key === "then" || typeof key === "symbol" ? undefined : any),
  apply: () => any,
  construct: () => any,
});

function makeEl() {
  const el = {
    hidden: false, textContent: "", value: "", disabled: false, dataset: {}, style: { setProperty() {} }, listeners: {},
    classList: { toggle() {}, add() {}, remove() {}, contains: () => false },
    addEventListener(type, fn) { (el.listeners[type] ||= []).push(fn); },
    removeEventListener() {}, setAttribute() {}, getAttribute: () => null, focus() {}, blur() {}, appendChild() {},
    closest: () => null,
  };
  return el;
}
const els = {};
const docListeners = {};
const document = {
  body: makeEl(), visibilityState: "visible",
  getElementById: (id) => (els[id] ||= makeEl()),
  createElement: () => makeEl(),
  addEventListener(type, fn) { (docListeners[type] ||= []).push(fn); },
};
document.getElementById("pair").hidden = true;  // paired: the pairing form is hidden
const winListeners = {};

const sockets = [];
const sent = [];
class FakeSocket {
  constructor(url) { this.url = url; this.readyState = 1; sockets.push(this); }
  send(text) { const msg = JSON.parse(text); if (msg.type === "phone_event") sent.push(msg); }
  close() {}
  hear(msg) { this.onmessage({ data: JSON.stringify(msg) }); }
  drop(code) { this.readyState = 3; this.onclose({ code }); }
}
FakeSocket.OPEN = 1;

const sources = [];
class FakeAudio {
  constructor() { this.state = "running"; this.destination = {}; this.onstatechange = null; this.sampleRate = 48000; }
  createMediaStreamSource() { return { connect() {} }; }
  createScriptProcessor() { micNode = { connect() {}, disconnect() {}, onaudioprocess: null }; return micNode; }
  createAnalyser() { return { connect() {}, getByteTimeDomainData() {} }; }
  createBuffer() { return {}; }
  createGain() { return { gain: {}, connect() {} }; }
  createBufferSource() {
    const s = { connect() {}, start() { s.started = true; }, stop() { s.stopped = true; }, onended: null };
    sources.push(s);
    return s;
  }
  decodeAudioData(bytes, resolve, reject) { if (bytes === "bad") reject(new Error("bad")); else resolve({}); }
  resume() { return Promise.resolve(); }
  become(state) { this.state = state; this.onstatechange(); }
}
let audio = null;
let micNode = null;
// About 100 ms of sound from the mic at one level, 0 (quiet) to 1. The clock moves with it (the echo tail, #1970).
const block = (level) => {
  clock += 100;
  micNode.onaudioprocess({ inputBuffer: { duration: 0.1, getChannelData: () => new Float32Array(4800).fill(level) } });
};
class TrackedAudio extends FakeAudio { constructor() { super(); audio = this; } }

const clips = { "/api/audio/good": "bytes", "/api/audio/bad": "bad" };  // anything else is gone (404)
const fetches = [];  // [url, method, Authorization] of each request but the clips
const answers = {};  // url -> [status, body] answers, taken in turn
async function fetchStub(url, opts = {}) {
  if (!(url in clips)) fetches.push([url, opts.method || "GET", (opts.headers || {}).Authorization || null]);
  if (answers[url] && answers[url].length) {
    const [status, body] = answers[url].shift();
    return { ok: status === 200, status, json: async () => body };
  }
  if (url === "/api/pair") return { ok: true, json: async () => ({ token: "new-token" }) };
  const bytes = clips[url];
  return { ok: !!bytes, status: bytes ? 200 : 404, arrayBuffer: async () => bytes, json: async () => ({}) };
}

let micAnswer = () => new Promise(() => {});  // the mic prompt is never answered
const store = { "arvex-phone-token": "tok", "arvex-phone-intro": "off" };
const context = {
  document, console, Promise, JSON, Math, Number, Object, Array, String, Error, Uint8Array, Float32Array,
  DataView, ArrayBuffer, Blob, URL, Event,
  Date: { now: () => clock },
  setTimeout: () => 0, clearTimeout() {}, setInterval: () => 0, clearInterval() {}, requestAnimationFrame() {},
  localStorage: { getItem: (k) => (k in store ? store[k] : null), setItem: (k, v) => { store[k] = v; },
    removeItem: (k) => { delete store[k]; } },
  location: { protocol: "https:", host: "phone.test", hash: "", pathname: "/" },
  history: { replaceState() {} },
  navigator: { mediaDevices: { getUserMedia: () => micAnswer() }, clipboard: any,
    wakeLock: { request: () => new Promise(() => {}) } },  // hands-free's screen lock: tests/test_phone_handsfree_js.py
  WebSocket: FakeSocket, AudioContext: TrackedAudio, fetch: fetchStub,
  matchMedia: () => ({ matches: false }), isSecureContext: true,
  addEventListener(type, fn) { (winListeners[type] ||= []).push(fn); },
  dispatchEvent() {},
  ArvexDashboard: any, ArvexQuick: any, ArvexPreview: any, ArvexStarting: any, ArvexApprove: any,
};
context.window = context;
vm.createContext(context);

const fire = (listeners, type) => (listeners[type] || []).forEach((fn) => fn({}));
const online = () => fire(winListeners, "online");  // the page reconnects at once (no waiting for retry timers)
const speak = (url) => sockets.at(-1).hear({ type: "speak", id: url, url });
const notes = [];  // what the error line said
const events = () => sent.map(({ event, reason, code, offline_s }) => [event, reason ?? code ?? null, offline_s ?? null]);

async function main() {
  if (scenario === "mic") {
    micAnswer = () => Promise.reject(Object.assign(new Error("Built-in Microphone (iPhone)"), { name: "NotAllowedError" }));
  }
  if (scenario === "wake") {
    const track = { readyState: "live", addEventListener() {}, stop() {} };
    micAnswer = async () => ({ getAudioTracks: () => [track], getTracks: () => [track] });
    answers["/api/voice?listen=wake"] = [[200, { awake: true }]];  // "ARVEX" on its own
    answers["/api/voice"] = [[200, { text: "what time is it" }]];
  } else if (scenario === "start") {
    vm.runInContext(fs.readFileSync(path.join(__dirname, "..", "web", "phone", "starting.js"), "utf-8"), context);
    answers["/starter/api/start"] = [[200, { ok: true, running: false }], [401, { ok: false }]];
  }
  if (eventsPath !== "none") vm.runInContext(fs.readFileSync(eventsPath, "utf-8"), context);
  for (const pagePath of pagePaths) vm.runInContext(fs.readFileSync(pagePath, "utf-8"), context);
  await settle();

  if (scenario === "reconnect") {
    sockets[0].drop(1006);  // never answered: not an outage worth a line
    online();
    sockets[1].hear({ type: "pong" });  // the link is up
    sockets[1].drop(1006);
    clock += 3000;
    online();  // one outage, however many retries
    sockets[2].drop(1006);
    online();
    clock += 1250;
    sockets[3].hear({ type: "pong" });
  } else if (scenario === "unpaired") {
    sockets[0].hear({ type: "pong" });
    sockets[0].drop(1006);
    document.visibilityState = "hidden";
    fire(docListeners, "visibilitychange");  // waits in the queue: the link is down
    document.visibilityState = "visible";
    fire(docListeners, "visibilitychange");
    sockets[1].drop(4401);  // forgotten at the PC
    document.getElementById("pair-code").value = "123456";
    for (const fn of els["pair-form"].listeners.submit) await fn({ preventDefault() {} });  // paired again
    sockets[2].hear({ type: "pong" });
  } else if (scenario === "audio") {
    sockets[0].hear({ type: "pong" });
    speak("/api/audio/good");
    await settle();
    audio.become("interrupted");  // a call comes in mid-clip
    audio.become("running");      // and ends
    sources.at(-1).onended();     // iOS lets the cut-off clip finish
    await settle();
    speak("/api/audio/good");
    await settle();
    sources.at(-1).onended();     // played to its end
    await settle();
    speak("/api/audio/missing");
    await settle();
    speak("/api/audio/bad");
    await settle();
    speak("/api/audio/good");
    await settle();
    audio.become("suspended");    // iOS pauses the context while the page shows
    sources.at(-1).onended();
    await settle();
    speak("/api/audio/good");
    await settle();
    sockets[0].drop(1006);        // the link drops mid-clip: logged now, sent when ARVEX answers again
    online();
    sockets[1].hear({ type: "pong" });
  } else if (scenario === "mic") {
    sockets[0].hear({ type: "pong" });
    fire(winListeners, "focus");  // back to the app: the mic is tried again, but refused only once in the log
    await settle();
  } else if (scenario === "wake") {
    sockets[0].hear({ type: "pong" });
    const sentence = async (loudBlocks) => {
      for (let i = 0; i < 3; i++) block(0);
      for (let i = 0; i < loudBlocks; i++) block(0.5);
      for (let i = 0; i < 10; i++) block(0);  // 1 s of quiet ends it
      await settle();
    };
    await sentence(2);  // a cough: too short to send
    await sentence(6);  // "ARVEX": answered awake
    await sentence(6);  // the request: sent without the wake word
  } else if (scenario === "start") {
    sockets[0].drop(1006);  // ARVEX is closed: starting.js asks the starter
    await settle();
    const tap = async () => { for (const fn of els.start.listeners.click) await fn({}); };
    await tap();
    notes.push(els.error.textContent);
    await tap();  // the PC has forgotten this phone
    notes.push(els.error.textContent);
  }
  console.log(JSON.stringify({ events: events(), sockets: sockets.length, raw: sent, fetches, notes }));
}
main().catch((err) => { console.error(err); process.exit(1); });
