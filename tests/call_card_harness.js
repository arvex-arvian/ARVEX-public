// Drives web/call-card.js in node with a tiny fake DOM and a manual clock, and prints what happened as JSON.
// Used by tests/test_web_call_card.py; usage: node call_card_harness.js <path to call-card.js> <scenario>
"use strict";

class El {
  constructor(tag) {
    this.tag = tag; this.className = ""; this.children = []; this.attrs = {}; this.textContent = "";
    this.dataset = {}; this.hidden = false; this.disabled = false; this.listeners = {};
    const owner = this;
    this.classList = {
      set: new Set(),
      add(...c) { c.forEach((x) => this.set.add(x)); },
      remove(...c) { c.forEach((x) => this.set.delete(x)); },
      toggle(c, on) { if (on === undefined ? !this.set.has(c) : on) this.set.add(c); else this.set.delete(c); },
      contains(c) { return this.set.has(c) || owner.className.split(" ").includes(c); },
    };
  }
  append(...kids) { this.children.push(...kids); }
  replaceChildren(...kids) { this.children = kids; }
  setAttribute(k, v) { this.attrs[k] = v; }
  addEventListener(name, fn) { (this.listeners[name] = this.listeners[name] || []).push(fn); }
  click() { if (!this.disabled) (this.listeners.click || []).forEach((fn) => fn()); }
}

// A manual clock: timers run only when the scenario moves time forward.
let now = 1_000_000;
let timers = [];
let nextId = 1;
globalThis.setTimeout = (fn, ms) => { const id = nextId++; timers.push({ id, at: now + ms, fn }); return id; };
globalThis.clearTimeout = (id) => { timers = timers.filter((t) => t.id !== id); };
Date.now = () => now;
function advance(ms) {
  const end = now + ms;
  for (;;) {
    const due = timers.filter((t) => t.at <= end).sort((a, b) => a.at - b.at)[0];
    if (!due) break;
    timers = timers.filter((t) => t !== due);
    now = due.at;
    due.fn();
  }
  now = end;
}

globalThis.window = globalThis;
const body = new El("body");
const doc = { body, activeElement: body, createElement: (tag) => new El(tag) };
require(process.argv[2]);

let portrait = false;
const sent = [];
const lib = window.ArvexCallCard.create({ doc, portrait: () => portrait, send: (m) => sent.push(m) });
const card = body.children[0];

const texts = (el) => [el.textContent].concat(...el.children.map(texts)).filter(Boolean);
const find = (cls, el = card) => {
  if (el.className.split(" ").includes(cls)) return el;
  for (const kid of el.children) { const hit = find(cls, kid); if (hit) return hit; }
  return null;
};
const all = (cls, el = card) => (el.className.split(" ").includes(cls) ? [el] : []).concat(...el.children.map((k) => all(cls, k)));
const shown = (el) => !!el && !el.hidden;
const base = { type: "call", id: "c1", who: "Luigi's", goal: "Table for 3, 7pm tonight" };
const view = () => ({
  open: lib.isOpen(), on: card.classList.contains("on"), calling: body.classList.contains("calling"),
  title: find("list-title") && find("list-title").textContent, goal: find("call-goal") && find("call-goal").textContent,
  chips: all("call-chip").map((c) => [c.textContent, c.className.replace("call-chip", "").trim()]),
  summary: shown(find("call-foot")) && find("call-summary") ? find("call-summary").textContent : null,
  tag: shown(find("call-foot")) && find("call-tag") ? [find("call-tag").className, find("call-tag").textContent] : null,
  lines: all("call-line").map((r) => [r.children[0].textContent, r.children[1].textContent]),
  hangup: shown(find("call-hangup")), note: shown(find("call-note")),
});

const scenarios = {
  dialing_lights_the_first_chip_and_shows_hang_up() {
    lib.show({ ...base, stage: "dialing", summary: "not yet", outcome: "booked" });
    return { ...view(), label: card.children[0].textContent, buttonTag: find("call-hangup").tag };
  },
  each_stage_lights_its_chip_and_dims_earlier_ones() {
    const out = {};
    for (const stage of ["on_call", "ended", "redial", "booked"]) {
      lib.show({ ...base, stage, summary: "7 is full, 8 is free", outcome: "call_back_needed" });
      out[stage] = view();
    }
    return out;
  },
  bad_messages_are_dropped() {
    const results = [null, {}, { ...base, stage: "ringing" }, { ...base, stage: "Dialing" }, { ...base, who: "", stage: "dialing" },
      { ...base, who: "   ", stage: "dialing" }, { ...base, who: 5, stage: "dialing" }, { ...base, stage: "toString" }]
      .map((m) => lib.show(m));
    return { results, ...view(), kids: card.children.length };
  },
  a_bad_outcome_drops_only_that_field() {
    lib.show({ ...base, stage: "ended", summary: "No answer", outcome: "maybe" });
    const bad = view();
    lib.show({ ...base, stage: "ended", summary: "No answer", outcome: "__proto__" });
    return { bad, proto: view() };
  },
  long_text_is_cut_and_only_the_last_six_lines_are_kept() {
    const lines = Array.from({ length: 9 }, (_, i) => [`L${i}`.padEnd(40, "x"), "t".repeat(400)]);
    lines.splice(3, 0, ["only one"], ["a", 2], "nope", null);
    lib.show({ ...base, who: "w".repeat(200), goal: "g".repeat(300), stage: "ended", summary: "s".repeat(500), lines });
    const v = view();
    return { who: v.title.length, goal: v.goal.length, summary: v.summary.length,
             lines: v.lines.map(([l, t]) => [l.slice(0, 2), l.length, t.length]) };
  },
  portrait_shows_three_lines() {
    portrait = true;
    lib.show({ ...base, stage: "on_call", lines: Array.from({ length: 6 }, (_, i) => ["ARVEX", `line ${i}`]) });
    return view().lines;
  },
  markup_is_shown_as_text() {
    lib.show({ ...base, who: "<img src=x onerror=1>", goal: "<b>x</b>", stage: "ended", summary: "<i>s</i>",
               lines: [["<u>L</u>", "<script>1</script>"]] });
    return view();
  },
  stays_up_during_the_call() {
    lib.show({ ...base, stage: "dialing" });
    advance(60000);
    lib.show({ ...base, stage: "on_call" });
    advance(10 * 60000);
    return view();
  },
  hides_twelve_seconds_after_ended_and_empties_the_dom() {
    lib.show({ ...base, stage: "ended", summary: "private" });
    advance(11999);
    const before = lib.isOpen();
    advance(1);
    const fading = { open: lib.isOpen(), on: card.classList.contains("on"), calling: body.classList.contains("calling") };
    advance(300);
    return { before, fading, text: texts(card), kids: card.children.length };
  },
  booked_also_hides_after_twelve_seconds() {
    lib.show({ ...base, stage: "booked" });
    advance(12000);
    return { open: lib.isOpen() };
  },
  a_redial_after_ended_cancels_the_hide() {
    lib.show({ ...base, stage: "ended" });
    advance(8000);
    lib.show({ ...base, stage: "redial" });
    advance(60000);
    return { open: lib.isOpen() };
  },
  hide_message_and_hide_now() {
    lib.show({ ...base, stage: "on_call" });
    lib.hide();
    advance(300);
    const faded = { open: lib.isOpen(), kids: card.children.length, calling: body.classList.contains("calling") };
    lib.show({ ...base, stage: "on_call" });
    lib.hide(true);
    const now_ = { open: lib.isOpen(), kids: card.children.length };
    lib.show({ ...base, stage: "on_call" });
    lib.hide();
    lib.hide(true);  // a confirm card opening while the card fades
    const fadeThenNow = { kids: card.children.length };
    lib.show({ ...base, stage: "on_call" });
    lib.hide();
    lib.hide();
    advance(300);
    return { faded, now: now_, fadeThenNow, twice: { kids: card.children.length }, timers: timers.length };
  },
  a_new_card_during_the_fade_stays() {
    lib.show({ ...base, stage: "on_call" });
    lib.hide();
    lib.show({ ...base, stage: "ended", summary: "back" });
    advance(1000);
    return view();
  },
  hang_up_sends_once_a_second_with_the_call_id() {
    lib.show({ ...base, stage: "on_call" });
    const button = find("call-hangup");
    button.click();
    const first = { sent: sent.slice(), disabled: button.disabled, note: view().note };
    button.click();
    advance(500);
    button.click();
    advance(500);
    const again = { disabled: button.disabled, sent: sent.length };
    button.click();
    return { first, again, sent: sent.length };
  },
  hang_up_note_stays_for_the_same_call_and_goes_for_a_new_one() {
    lib.show({ ...base, stage: "on_call" });
    find("call-hangup").click();
    lib.show({ ...base, stage: "ended", summary: "Hung up by Dilshan" });
    const ended = view();
    lib.show({ ...base, id: "c2", stage: "dialing" });
    return { ended, next: view() };
  },
  no_hang_up_once_the_call_is_over() {
    lib.show({ ...base, stage: "on_call" });
    const button = find("call-hangup");
    lib.show({ ...base, stage: "booked" });
    button.click();  // a stale press, if the browser still delivered it
    return { hangup: view().hangup, sent };
  },
  a_bad_id_is_not_sent() {
    lib.show({ ...base, id: "../x y", stage: "dialing" });
    find("call-hangup").click();
    return sent;
  },
  owns_enter_and_space_only_on_its_focused_button() {
    const before = lib.ownsKey({ key: "Enter", code: "Enter" });
    lib.show({ ...base, stage: "on_call" });
    const unfocused = lib.ownsKey({ key: "Enter", code: "Enter" });
    doc.activeElement = find("call-hangup");
    return { before, unfocused, enter: lib.ownsKey({ key: "Enter", code: "Enter" }),
             space: lib.ownsKey({ key: " ", code: "Space" }), other: lib.ownsKey({ key: "o", code: "KeyO" }) };
  },
};

process.stdout.write(JSON.stringify(scenarios[process.argv[3]]()));
