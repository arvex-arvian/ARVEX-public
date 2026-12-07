// Runs web/app.js and its parts (#1780) in node with a fake DOM, a fake WebSocket and stub cards and face designs,
// feeds it backend messages and keys, and prints what the page did as JSON. Used by tests/test_web_split.py;
// usage: node app_js_harness.js <query string> <app.js parts, in load order>
"use strict";

class El {
  constructor(tag) {
    this.tag = tag; this.className = ""; this.children = []; this.dataset = {}; this.attrs = {}; this.style = {};
    this.listeners = {}; this.hidden = false; this.textContent = ""; this.value = ""; this.parent = null;
    this.style.setProperty = (k, v) => { this.style[k] = v; };
    this.style.removeProperty = (k) => { delete this.style[k]; };
    const set = new Set();
    this.classList = {
      set, add: (c) => set.add(c), remove: (c) => set.delete(c), contains: (c) => set.has(c),
      toggle: (c, on) => { if (on === undefined ? !set.has(c) : on) set.add(c); else set.delete(c); },
    };
  }
  append(...kids) { for (const kid of kids) { kid.remove(); kid.parent = this; this.children.push(kid); } }
  appendChild(kid) { this.append(kid); }
  insertBefore(kid, ref) {
    kid.remove();
    kid.parent = this;
    const at = ref ? this.children.indexOf(ref) : -1;
    if (at < 0) this.children.push(kid); else this.children.splice(at, 0, kid);
  }
  get cssVars() { return Object.fromEntries(Object.entries(this.style).filter(([k]) => k.startsWith("--"))); }
  replaceChildren(...kids) { this.children = []; this.append(...kids); }
  remove() { if (this.parent) this.parent.children.splice(this.parent.children.indexOf(this), 1); this.parent = null; }
  querySelector(sel) { return this.children.find((kid) => sel === `.${kid.className}`) || null; }
  setAttribute(k, v) { this.attrs[k] = v; }
  removeAttribute(k) { delete this.attrs[k]; }
  addEventListener(name, fn) { (this.listeners[name] = this.listeners[name] || []).push(fn); }
  focus() {} blur() {}
}

const [query, ...parts] = process.argv.slice(2);
const ids = new Map();
const body = new El("body");
const frames = [];
globalThis.window = globalThis;
globalThis.document = {
  body, hidden: false, activeElement: body, fullscreenElement: null, documentElement: new El("html"),
  listeners: {},
  getElementById: (id) => { if (!ids.has(id)) ids.set(id, new El(id)); return ids.get(id); },
  createElement: (tag) => new El(tag),
  createElementNS: (ns, tag) => new El(tag),
  addEventListener(name, fn) { (this.listeners[name] = this.listeners[name] || []).push(fn); },
};
globalThis.location = { search: query, protocol: "http:", host: "127.0.0.1:8765", pathname: "/", reloaded: 0,
                        reload() { this.reloaded++; } };
globalThis.history = { replaceState() {} };
globalThis.matchMedia = () => ({ matches: false });
globalThis.requestAnimationFrame = (fn) => frames.push(fn);
globalThis.AudioContext = class {
  constructor() { this.state = "running"; this.destination = {}; }
  createAnalyser() { return { connect() {}, getByteTimeDomainData() {} }; }
  async resume() {}
};

const sockets = [];
globalThis.WebSocket = class {
  constructor(url) { this.url = url; this.readyState = 0; this.sent = []; sockets.push(this); }
  send(text) { this.sent.push(JSON.parse(text)); }
};
globalThis.WebSocket.OPEN = 1;

const calls = [];
const stub = (name, extra = {}) => new Proxy(extra, {
  get: (target, key) => (key in target ? target[key] : (...args) => { calls.push(`${name}.${String(key)}`); }),
});
window.ArvexLayout = { create: () => stub("layout") };
window.ArvexNotesSign = { create: () => stub("notesSign") };
window.ArvexListCard = { create: () => stub("listCard", { isOpen: () => false }) };
window.ArvexCallCard = { create: () => stub("callCard", { isOpen: () => false, ownsKey: () => false, show: () => true }) };
window.ArvexGatePanel = { create: () => stub("gatePanel", { isOpen: () => false }) };
window.ArvexConfirmCard = { create: () => stub("confirmCard", { isOpen: () => false, key: () => false }) };
window.ArvexEnrol = { create: () => stub("enrol", { isOpen: () => false }) };
window.ArvexTvBoard = { create: () => stub("tvBoard", { key: (e) => { calls.push(`tvBoard.key ${e.key}`); return false; } }) };
const design = (name) => class {
  constructor() { calls.push(`new ${name}`); }
  setState(s) { this.state = s; } setMicLevel() {} setSpeechLevel() {} destroy() { calls.push(`destroy ${name}`); }
  setPalette(p, instant) { palettes.push({ design: name, primary: p ? p.primary : null, instant: !!instant }); }
};
const palettes = [];  // every setPalette a design got (#1239)
window.ArvexFaces = { contour: design("contour"), lifelike: design("lifelike") };

document.getElementById("memory-panel").hidden = true;  // hidden in index.html until M opens it
require(require("path").join(__dirname, "..", "web", "script-lang.js"));  // index.html loads it before the parts (#75)
for (const path of parts) require(path);

const flush = () => frames.splice(0).forEach((fn) => fn(performance.now()));
const ws = sockets[0];
const receive = (msg) => ws.onmessage({ data: JSON.stringify(msg) });
const key = (k, code = "") => document.listeners.keydown.forEach((fn) => fn({
  key: k, code, preventDefault() {}, target: {} }));
const text = (id) => document.getElementById(id).textContent;
const out = { demo: !ws };

if (ws) {
  ws.readyState = 1;
  ws.onopen();
  receive({ type: "state", state: "listening", build: "b1" });
  flush();
  out.listening = { state: body.dataset.state, status: text("status"), caption: text("caption"),
                    shown: ids.get("caption").classList.contains("show") };
  receive({ type: "level", value: 0.5 });
  out.captionAfterTalk = ids.get("caption").classList.contains("show");
  receive({ type: "transcript", role: "user", text: "what time is it" });
  receive({ type: "timer", items: [{ id: "s1", kind: "stopwatch", label: "", started_at: Date.now() / 1000 - 5 }] });
  out.timers = { hidden: ids.get("timers").hidden, count: ids.get("timers").children.length };
  key("s");
  receive({ type: "alert", id: "a1", title: "CI failed", text: "tests red", at: 1, urgent: false, hold_s: 20 });
  key("a");
  out.alertState = body.dataset.state;  // an alert never changes the face's state (#84)
  receive({ type: "face", face: "next" });
  out.face = { design: window.arvex.face.design, body: body.dataset.face };
  // The backend's theme message, then "theme off", then key E (#1239)
  const rose = { primary: "#8a93a6", secondary: "#ff7aa2", listen: "#ffb3c8", think: "#ffb04a", speak: "#f4f6ff",
                 core: "#ff6f96", glow: "#ffd6e2", background: "#100709" };
  receive({ type: "theme", name: "White and rose", palette: rose });
  out.theme = { vars: body.cssVars, primary: palettes[palettes.length - 1].primary };
  receive({ type: "theme", name: null, palette: null });
  out.themeOff = { vars: body.cssVars, primary: palettes[palettes.length - 1].primary };
  key("e");
  receive({ type: "capture", source: "camera" });
  out.capture = text("capture-flash");
  key("p");
  out.fpsShown = body.children.some((el) => el.className === "fps-meter" && !el.hidden);
  receive({ type: "state", state: "speaking", build: "b2" });
  out.reloaded = location.reloaded;
  out.lastUser = window.arvex.lastUser;
  // Sinhala lines get lang="si"; an English line or sleep takes it away again (#75).
  const lang = (id) => ids.get(id).attrs.lang || null;
  out.lang = { caption: lang("caption") };
  receive({ type: "transcript", role: "user", text: "Chrome එක open කරන්න" });
  out.lang.mixed = { user: lang("user-line"), arvex: lang("arvex-line") };
  receive({ type: "transcript", role: "assistant", text: "ආයුබෝවන්, ඔබට කොහොමද?" });
  out.lang.reply = lang("arvex-line");
  receive({ type: "transcript", role: "user", text: "open notepad" });
  out.lang.english = { user: lang("user-line"), arvex: lang("arvex-line") };
  receive({ type: "transcript", role: "system", text: "ශ්‍රී ලංකාව" });
  out.lang.system = { user: lang("user-line"), arvex: lang("arvex-line") };
  receive({ type: "state", state: "sleeping" });
  out.lang.asleep = { arvex: lang("arvex-line"), text: text("arvex-line") };
  ws.onclose();
  out.offline = { link: text("link-label"), status: text("status") };
  out.sent = ws.sent;
} else {
  flush();
  out.state = body.dataset.state;
  out.status = text("status");
  out.link = text("link-label");
  out.themeVars = body.cssVars;
  key("v");  // the next face design keeps the theme (#1239)
  out.palettes = palettes;
}
out.calls = calls;
process.stdout.write(JSON.stringify(out) + "\n", () => process.exit(0));
