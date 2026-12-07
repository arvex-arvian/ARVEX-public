// Drives web/list-card.js in node with a tiny fake DOM and a manual clock, and prints what happened as JSON.
// Used by tests/test_web.py; usage: node list_card_harness.js <path to list-card.js> <scenario>
"use strict";

class El {
  constructor(tag) {
    this.tag = tag; this.className = ""; this.children = []; this.attrs = {}; this.textContent = "";
    this.style = { props: {}, setProperty(k, v) { this.props[k] = v; } };
    const owner = this;
    this.classList = {
      set: new Set(),
      add(...c) { c.forEach((x) => this.set.add(x)); },
      remove(...c) { c.forEach((x) => this.set.delete(x)); },
      contains(c) { return this.set.has(c) || owner.className.split(" ").includes(c); },
    };
  }
  append(...kids) { this.children.push(...kids); }
  replaceChildren(...kids) { this.children = kids; }
  setAttribute(k, v) { this.attrs[k] = v; }
}

// A manual clock: timers run only when the scenario moves time forward.
let now = 0;
let timers = [];
let nextId = 1;
globalThis.setTimeout = (fn, ms) => { const id = nextId++; timers.push({ id, at: now + ms, fn }); return id; };
globalThis.clearTimeout = (id) => { timers = timers.filter((t) => t.id !== id); };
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
const doc = { body, createElement: (tag) => new El(tag) };
require(require("path").join(require("path").dirname(process.argv[2]), "list-card-bars.js"));  // first, as in index.html
require(process.argv[2]);

let portrait = false;
const lib = window.ArvexListCard.create({ doc, portrait: () => portrait });
const card = body.children[0];

const texts = (el) => [el.textContent].concat(...el.children.map(texts)).filter(Boolean);
const rows = () => card.children.filter((c) => c.className.startsWith("list-row"));
const row = (el) => ({ text: el.children[1].textContent, done: el.classList.contains("done"), changed: el.classList.contains("changed") });
const items = (...names) => names.map((text) => ({ text, done: false }));
const on = () => card.classList.contains("on");

const scenarios = {
  shows_name_open_first_and_done_last() {
    lib.show({ type: "list", name: "shopping", changed: null, items: [
      { text: "batteries", done: true }, { text: "milk", done: false }, { text: "eggs", done: false }] });
    return { on: on(), title: card.children[1].textContent, label: card.children[0].textContent, rows: rows().map(row) };
  },
  caps_rows_with_a_more_line() {
    lib.show({ name: "to-do", items: items(...Array.from({ length: 11 }, (_, i) => `item ${i}`)) });
    const more = card.children[card.children.length - 1];
    return { rows: rows().length, more: more.textContent, moreClass: more.className };
  },
  caps_rows_in_portrait() {
    portrait = true;
    lib.show({ name: "to-do", items: items(...Array.from({ length: 11 }, (_, i) => `item ${i}`)) });
    return { rows: rows().length, more: card.children[card.children.length - 1].textContent };
  },
  exactly_eight_items_have_no_more_line() {
    lib.show({ name: "to-do", items: items(...Array.from({ length: 8 }, (_, i) => `item ${i}`)) });
    return { rows: rows().length, children: card.children.length };
  },
  markup_is_shown_as_text() {
    lib.show({ name: "<img src=x onerror=1>", items: items("<b>milk</b>") });
    return { title: card.children[1].textContent, row: rows()[0].children[1].textContent, tags: rows()[0].children.map((c) => c.tag) };
  },
  malformed_messages_are_ignored() {
    lib.show(null); lib.show({}); lib.show({ name: 5, items: [] }); lib.show({ name: "x", items: "no" });
    return { open: lib.isOpen(), on: on(), kids: card.children.length };
  },
  bad_items_are_dropped() {
    lib.show({ name: "x", items: [null, 3, { text: 4 }, { text: "  " }, { text: "ok", done: "yes" }] });
    return { rows: rows().map(row) };
  },
  long_text_is_cut() {
    lib.show({ name: "x", items: items("a".repeat(500)) });
    return { len: rows()[0].children[1].textContent.length };
  },
  changed_item_is_highlighted_then_released() {
    lib.show({ name: "shopping", changed: "Coffee", items: items("milk", "coffee") });
    const during = rows().map(row);
    advance(2499);
    const stillHeld = rows().map(row);
    advance(2);
    return { during, stillHeld, after: rows().map(row) };
  },
  ticked_item_stays_in_place_struck_then_moves_to_done() {
    lib.show({ name: "shopping", changed: "milk", items: [{ text: "milk", done: true }, { text: "eggs", done: false }, { text: "tea", done: false }] });
    const during = rows().map(row);
    advance(2600);
    return { during, after: rows().map(row) };
  },
  replacing_keeps_the_card_on_and_swaps_contents() {
    lib.show({ name: "a", items: items("one") });
    advance(5000);
    lib.show({ name: "b", items: items("two") });
    return { on: on(), title: card.children[1].textContent, rows: rows().map(row), timers: timers.length };
  },
  auto_hides_after_twelve_seconds_and_empties_the_dom() {
    lib.show({ name: "secret", items: items("private thing") });
    advance(11999);
    const before = { open: lib.isOpen(), on: on() };
    advance(1);
    const fading = { open: lib.isOpen(), on: on(), kids: card.children.length };
    advance(300);
    return { before, fading, text: texts(card), kids: card.children.length };
  },
  hide_clears_text_and_a_hide_with_nothing_open_is_harmless() {
    lib.hide();
    lib.show({ name: "secret", items: items("private thing") });
    lib.hide();
    advance(300);
    lib.hide();
    return { open: lib.isOpen(), on: on(), kids: card.children.length };
  },
  hide_now_empties_at_once() {
    lib.show({ name: "secret", items: items("private thing") });
    lib.hide(true);
    return { open: lib.isOpen(), on: on(), kids: card.children.length };
  },
  speaking_holds_the_clock_until_speech_ends() {
    lib.onState("thinking");
    lib.show({ name: "a", items: items("one") });
    lib.onState("speaking");
    advance(30000);
    const whileSpeaking = lib.isOpen();
    lib.onState("idle");
    advance(11999);
    const justBefore = lib.isOpen();
    advance(1);
    return { whileSpeaking, justBefore, after: lib.isOpen() };
  },
  next_listening_turn_hides_it_once_but_a_repeat_does_not_matter() {
    lib.show({ name: "a", items: items("one") });
    lib.onState("listening");
    const hidden = lib.isOpen();
    lib.show({ name: "a", items: items("one") });
    lib.onState("listening");  // the same turn again
    return { hidden, stillShown: lib.isOpen() };
  },
  follow_up_listen_keeps_the_card_and_runs_the_clock() {
    lib.onState("thinking");
    lib.show({ name: "a", items: items("one") });
    lib.onState("speaking");
    advance(20000);
    lib.onState("listening", "follow-up");  // what the backend sends straight after every reply
    const afterSpeech = lib.isOpen();
    lib.onState("thinking", "transcribing");  // ARVEX's own echo, ignored: it listens on
    lib.onState("listening", "follow-up");
    advance(11999);
    const justBefore = lib.isOpen();
    advance(1);
    return { afterSpeech, justBefore, after: lib.isOpen() };
  },
  a_request_heard_in_the_follow_up_hides_it() {
    lib.onState("thinking");
    lib.show({ name: "a", items: items("one") });
    lib.onState("speaking");
    lib.onState("listening", "follow-up");
    lib.onState("thinking", "transcribing");
    const transcribing = lib.isOpen();
    lib.onState("thinking", "");  // a real request: the next turn
    return { transcribing, after: lib.isOpen() };
  },
  a_fresh_turn_after_the_follow_up_hides_it() {
    lib.show({ name: "a", items: items("one") });
    lib.onState("speaking");
    lib.onState("listening", "follow-up");
    lib.onState("idle", "");
    const idle = lib.isOpen();
    lib.onState("listening", "");  // wake word or hotkey
    return { idle, after: lib.isOpen() };
  },
  a_tool_step_inside_the_reply_does_not_hide_it() {
    lib.onState("thinking");
    lib.show({ name: "a", items: items("one") });
    lib.onState("speaking");
    lib.onState("thinking", "");
    lib.onState("speaking");
    return { open: lib.isOpen() };
  },
  sticky_card_never_auto_hides() {
    lib.show({ name: "a", items: items("one") }, { sticky: true });
    advance(60000);
    return { open: lib.isOpen(), on: on() };
  },
  a_new_card_cancels_the_old_clear() {
    lib.show({ name: "a", items: items("one") });
    lib.hide();
    lib.show({ name: "b", items: items("two") });
    advance(1000);
    return { open: lib.isOpen(), on: on(), title: card.children[1].textContent };
  },
  // --- the bar card (#788) ---
  bars_show_one_row_per_day_with_a_tick_and_a_note() {
    lib.show(speedWeek());
    return bars();
  },
  bars_in_portrait_show_the_last_five_days() {
    portrait = true;
    lib.show(speedWeek());
    return bars();
  },
  bars_drop_bad_values_and_clamp_big_ones() {
    lib.show({ name: "Today —", kind: "bars", label: "Reply speed · first word", ref: "1.8", note: 7, items: [
      { text: "Mon", value: "1.2" }, { text: "Tue", value: NaN }, { text: "", value: 1 }, null,
      { text: "<b>Wed</b>", value: 99 }, { text: "Thu", value: -2 }] });
    return bars();
  },
  bars_hide_like_any_card() {
    lib.show(speedWeek());
    lib.onState("speaking");
    lib.onState("idle", "");
    advance(12000);
    advance(300);
    return { open: lib.isOpen(), kids: card.children.length };
  },
  a_list_after_bars_is_a_list_again() {
    lib.show(speedWeek());
    lib.show({ name: "shopping", items: items("milk") });
    return { label: card.children[0].textContent, aria: card.attrs["aria-label"], rows: rows().map(row) };
  },
};

function speedWeek() {
  const week = [["Tue", 1.0], ["Wed", 1.6], ["Thu", 1.9], ["Fri", 1.7], ["Sun", 1.8], ["Mon", 1.7]];
  return { type: "list", kind: "bars", name: "Today 2.6 s", label: "Reply speed · first word", ref: 1.8,
    note: "Last 7 days 1.8 s · slowest: the voice", slow: true, items: [
      ...week.map(([text, value]) => ({ text, value, today: false })), { text: "Today", value: 2.6, today: true }] };
}

function bars() {
  const foot = card.children.find((c) => c.className.includes("bar-note"));
  return {
    label: card.children[0].textContent, title: card.children[1].textContent, aria: card.attrs["aria-label"],
    rows: rows().map((r) => {
      const [day, track, value] = r.children;
      const tick = track.children[1];
      return { day: day.textContent, value: value.textContent, bar: track.children[0].style.props["--bar"],
               tick: tick ? tick.style.left : null, today: r.classList.contains("today") };
    }),
    note: foot ? foot.children.map((c) => [c.className, c.textContent]) : null,
  };
}

process.stdout.write(JSON.stringify(scenarios[process.argv[3]]()));
