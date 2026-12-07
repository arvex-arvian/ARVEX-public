// Drives web/phone/approve.js (#14) in node with a tiny fake DOM and a fake navigator.credentials.
// usage: node approve_harness.js <path to approve.js>; prints what happened as JSON.
"use strict";
class El {
  constructor() { this.textContent = ""; this.hidden = true; this.disabled = false; this.l = {}; }
  addEventListener(name, fn) { this.l[name] = fn; }
  click() { return this.l.click(); }
}
globalThis.window = globalThis;
require(process.argv[2]);
const els = {};
const $ = (id) => (els[id] ||= new El());
const sent = [], gets = [], posts = [], errors = [];
const intervals = [];
let refuse = false;
const bytes = (...b) => new Uint8Array(b).buffer;
const credentials = {
  async get(o) {
    gets.push({ challenge: [...new Uint8Array(o.publicKey.challenge)], rpId: o.publicKey.rpId,
      uv: o.publicKey.userVerification, allow: [...new Uint8Array(o.publicKey.allowCredentials[0].id)] });
    if (refuse) throw new Error("NotAllowedError");
    return { rawId: bytes(9), response: { clientDataJSON: bytes(1, 2), authenticatorData: bytes(3), signature: bytes(255, 254) } };
  },
  async create(o) {
    gets.push({ create: [...new Uint8Array(o.publicKey.challenge)], user: [...new Uint8Array(o.publicKey.user.id)] });
    return { rawId: bytes(7), response: { clientDataJSON: bytes(1), getAuthenticatorData: () => bytes(2),
      getPublicKey: () => bytes(3), getPublicKeyAlgorithm: () => -7 } };
  },
};
const card = ArvexApprove.create({
  byId: $, send: (m) => { sent.push(m); return true; }, credentials, getToken: () => "tok",
  fetch: async (url, o) => {
    posts.push({ url, auth: o.headers.Authorization, body: o.body ? JSON.parse(o.body) : null });
    if (url === "/api/passkey/options") {
      return { ok: true, json: async () => ({ ok: true, options: { challenge: "BQY", user: { id: "CA", name: "n" } } }) };
    }
    return { ok: true, json: async () => ({ ok: true }) };
  },
  setInterval: (fn) => { intervals.push(fn); return intervals.length; }, clearInterval() {},
  setTimeout: () => 1, clearTimeout() {}, showError: (text, calm) => errors.push([text, !!calm]),
});
const W = { challenge: "AQID", rp_id: "pc.ts.net", cred_id: "BA" };
const out = {};
(async () => {
  card.show({ type: "confirm", id: "q1", tier: "confirm", action: "Text <b>Mum</b>. Shall I go ahead?", seconds: 10 });
  out.plain = { approveHidden: $("confirm-approve").hidden, note: $("confirm-note").textContent,
    action: $("confirm-action").textContent, left: $("confirm-left").textContent, shown: !$("confirm-card").hidden };
  card.show({ type: "confirm", id: "q1", tier: "strong", action: "x", seconds: 10, webauthn: W });
  out.strong = { approveHidden: $("confirm-approve").hidden, note: $("confirm-note").textContent };
  card.show({ type: "confirm", id: "q2", tier: "confirm", action: "y", seconds: 3, webauthn: W });
  out.face = { approveHidden: $("confirm-approve").hidden };
  refuse = true; await $("confirm-approve").click();
  out.cancelled = { note: $("confirm-note").textContent, disabled: $("confirm-approve").disabled, sent: sent.length };
  refuse = false; await $("confirm-approve").click();
  $("confirm-deny").click();
  card.close("other"); out.stillOpen = card.isOpen();
  card.close("q2"); out.closed = !card.isOpen() && $("confirm-card").hidden;
  card.show({ type: "confirm", id: "q3", tier: "confirm", action: "z", seconds: 1 });
  for (let i = 0; i < 3; i++) intervals[intervals.length - 1]();
  out.expired = !card.isOpen();
  await card.offerSetup({ type: "passkey_setup", seconds: 120 });
  out.setupShown = !$("faceid-setup").hidden;
  await $("faceid-setup").click();
  out.setupHidden = $("faceid-setup").hidden;
  Object.assign(out, { sent, gets, posts, errors });
  console.log(JSON.stringify(out));
})().catch((e) => { console.error("FAIL", e); process.exit(1); });
