// Drives web/confirm-card.js in node with a tiny fake DOM and prints what happened as JSON.
// Used by tests/test_web.py; usage: node confirm_card_harness.js <confirm-card.js and its parts, in load order> <scenario>
"use strict";

class El {
  constructor(tag) {
    this.tag = tag; this.className = ""; this.children = []; this.dataset = {}; this.attrs = {};
    this.listeners = {}; this.hidden = false; this.textContent = ""; this.styles = {};
    const owner = this;
    this.classList = {
      set: new Set(),
      add(c) { this.set.add(c); }, remove(c) { this.set.delete(c); },
      contains(c) { return this.set.has(c) || owner.className.split(" ").includes(c); },
      toggle(c, on) { if (on) this.set.add(c); else this.set.delete(c); },
    };
    this.style = { setProperty: (k, v) => { this.styles[k] = v; } };
  }
  append(...kids) { this.children.push(...kids); }
  setAttribute(k, v) { this.attrs[k] = v; }
  addEventListener(name, fn) { this.listeners[name] = fn; }
  click() { this.listeners.click({ stopPropagation() {} }); }
}

globalThis.window = globalThis;
const body = new El("body");
const doc = { body, createElement: (tag) => new El(tag) };
const scenario = process.argv[process.argv.length - 1];
for (const path of process.argv.slice(2, -1)) require(path);

const sent = [];
const confirming = [];
const card = window.ArvexConfirmCard.create({
  doc, send: (m) => sent.push(m), setConfirming: (on) => confirming.push(on), reducedMotion: () => false,
});
const [cardEl, stripEl] = body.children;
const find = (root, cls) => {
  if (root.className.split(" ").includes(cls)) return root;
  for (const kid of root.children) { const hit = find(kid, cls); if (hit) return hit; }
  return null;
};
const yes = find(cardEl, "yes"), no = find(cardEl, "no");
const summary = find(cardEl, "confirm-summary"), hint = find(cardEl, "confirm-hint");
const out = {};
const open = (tier, id = "c1", text = "Shut down the PC <b>now</b>") =>
  card.show({ type: "confirm", id, tier, summary: text, timeout: 20 });

const scenarios = {
  confirm_opens() {
    open("confirm");
    Object.assign(out, { on: cardEl.classList.contains("on"), summary: summary.textContent, yesHidden: yes.hidden,
      hintHidden: hint.hidden, confirming, open: card.isOpen() });
  },
  yes_and_no_send_replies() {
    open("confirm"); yes.click(); no.click();
    out.sent = sent;
  },
  strong_has_no_yes() {
    open("strong");
    yes.click(); card.key({ key: "y" }); card.key({ key: "Y" });  // nothing may be sent for Yes
    no.click();
    Object.assign(out, { yesHidden: yes.hidden, hint: hint.textContent, hintHidden: hint.hidden, sent });
  },
  keys() {
    open("confirm"); const y = card.key({ key: "y" }); const n = card.key({ key: "N" }); const x = card.key({ key: "q" });
    Object.assign(out, { y, n, x, sent });
  },
  keys_with_no_card() {
    out.used = card.key({ key: "y" }); out.sent = sent;
  },
  malformed_confirm_is_ignored() {
    card.show({ type: "confirm" }); card.show({ id: 7, summary: "x" }); card.show(null);
    Object.assign(out, { open: card.isOpen(), on: cardEl.classList.contains("on"), confirming });
  },
  done_closes_even_for_another_id() {
    open("confirm", "c1"); card.done({ type: "confirm_done", id: "zzz", outcome: "timeout" });
    Object.assign(out, { open: card.isOpen(), outcome: cardEl.dataset.outcome, label: find(cardEl, "confirm-label").textContent,
      confirming });
  },
  no_reply_after_done() {
    open("confirm"); card.done({ outcome: "approved" }); yes.click(); no.click(); card.key({ key: "y" });
    out.sent = sent;
  },
  strip() {
    card.onAction({ id: "a1", text: "Opening Chrome", status: "running" });
    card.onJob({ running: 2 });
    const text = find(stripEl, "strip-text"), jobs = find(stripEl, "strip-jobs");
    out.during = [text.textContent, jobs.textContent, stripEl.classList.contains("on")];
    card.onAction({ id: "a1", text: "Opening Chrome", status: "done" });
    out.done = text.textContent;
    card.onJob({ running: 1 });
    out.one = jobs.textContent;
    card.onJob({ running: 0 });
    out.none = [jobs.textContent, stripEl.classList.contains("on")];  // the done text is still held
    card.onAction({ id: "a2", text: "x", status: "bogus" });
    card.onJob({ running: "lots" });
    out.bad = jobs.textContent;
    card.reset();
    out.reset = [text.textContent, stripEl.classList.contains("on")];
  },
  strip_ignores_stale_done() {
    card.onAction({ id: "a1", text: "First", status: "running" });
    card.onAction({ id: "a2", text: "Second", status: "running" });
    card.onAction({ id: "a1", text: "First", status: "failed" });  // a1 is old; a2 still runs
    out.text = find(stripEl, "strip-text").textContent;
    reset_timers();
  },
  reset_closes() {
    open("strong"); card.reset();
    Object.assign(out, { open: card.isOpen(), on: cardEl.classList.contains("on"), confirming });
  },
};

function reset_timers() { card.reset(); }

scenarios[scenario]();
// Exit only after stdout is flushed: on Windows a pipe can lose output if the process exits first.
// The exit also stops the card's timers from holding the harness open.
process.stdout.write(JSON.stringify(out) + "\n", () => process.exit(0));
