// Drives web/gate-panel.js in node with a tiny fake DOM and a manual clock, and prints what happened as JSON.
// Used by tests/test_web_gate_panel.py; usage: node gate_panel_harness.js <path to gate-panel.js> <scenario>
"use strict";

class El {
  constructor(tag) {
    this.tag = tag; this.className = ""; this.children = []; this.attrs = {}; this.textContent = ""; this.hidden = false;
    this.listeners = {};
    this.style = { props: {}, setProperty(k, v) { this.props[k] = v; } };
    const owner = this;
    this.classList = {
      add(...c) { owner.className = [...new Set(owner.className.split(" ").filter(Boolean).concat(c))].join(" "); },
      remove(...c) { owner.className = owner.className.split(" ").filter((x) => x && !c.includes(x)).join(" "); },
      contains(c) { return owner.className.split(" ").includes(c); },
    };
  }
  append(...kids) { this.children.push(...kids); }
  replaceChildren(...kids) { this.children = kids; }
  setAttribute(k, v) { this.attrs[k] = v; }
  addEventListener(kind, fn) { this.listeners[kind] = fn; }
  set innerHTML(v) { throw new Error("innerHTML used"); }
}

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
require(process.argv[2]);

let closes = 0;
const lib = window.ArvexGatePanel.create({ doc, onClose: () => { closes++; } });
const panel = body.children[0];
const [head, limits, empty, list] = panel.children;
const on = () => panel.classList.contains("on");
const texts = (el) => [el.textContent].concat(...el.children.map(texts)).filter(Boolean);
const row = (li) => {
  const [time, score, tag, bar] = li.children;
  const tick = bar.children.find((c) => c.className === "gate-tick");
  return { time: time.textContent, score: score.textContent, media: tag.textContent === "media",
    fill: bar.children[0].style.props["--score"], tick: tick ? tick.style.left : null, isNew: li.classList.contains("new") };
};
const rows = () => list.children.map(row);
// 2026-11-06 21:04:17 and earlier, in UTC (the test runs node with TZ=UTC)
const AT = Date.UTC(2026, 10, 6, 21, 4, 17) / 1000;
const event = (items, extra) => Object.assign({ type: "voices_ignored", items, threshold: 0.4, media_threshold: 0.55 }, extra);

const scenarios = {
  hidden_on_load_and_events_while_shut_show_nothing() {
    lib.update(event([{ at: AT, score: 0.41, media: true }]));
    return { on: on(), open: lib.isOpen(), rows: list.children.length, emptyHidden: empty.hidden,
      role: panel.attrs.role, title: head.children[0].textContent, modal: panel.attrs["aria-modal"] || null };
  },
  rows_show_time_score_media_and_threshold_ticks() {
    lib.show();
    lib.update(event([{ at: AT, score: 0.41, media: true }, { at: AT - 375, score: 0.364, media: false }]));
    return { on: on(), rows: rows(), limits: limits.textContent, limitsHidden: limits.hidden, emptyHidden: empty.hidden };
  },
  at_most_five_rows_and_bad_items_dropped() {
    lib.show();
    const items = [null, { at: "x", score: 0.1 }, { at: AT, score: NaN }, { at: AT, score: 0.2, media: "yes" }];
    for (let i = 0; i < 7; i++) items.push({ at: AT - i, score: 0.1 * i, media: false });
    lib.update(event(items));
    return { rows: rows() };
  },
  empty_list_says_so_and_no_gate_hides_the_limits() {
    lib.show();
    const opened = { emptyHidden: empty.hidden, rows: list.children.length };
    lib.update(event([], { threshold: null, media_threshold: null }));
    return { opened, emptyHidden: empty.hidden, emptyText: empty.textContent, limitsHidden: limits.hidden,
      limits: limits.textContent };
  },
  malformed_messages_are_ignored() {
    lib.show();
    lib.update(event([{ at: AT, score: 0.3 }]));
    lib.update(null); lib.update({}); lib.update({ items: "no" });
    return { rows: rows().length, limits: limits.textContent };
  },
  a_new_voice_updates_in_place_and_tints_the_top_row() {
    lib.show();
    lib.update(event([{ at: AT - 60, score: 0.3 }]));
    const first = rows();
    advance(30_000);
    lib.update(event([{ at: AT, score: 0.2 }, { at: AT - 60, score: 0.3 }]));
    const during = rows();
    advance(2499);
    const held = rows()[0].isNew;
    advance(2);
    const after = rows()[0].isNew;
    advance(55_000);  // 87.5 s after opening: the update restarted the 60 s timer
    const stillOpen = lib.isOpen();
    return { first, during, held, after, stillOpen, on: on() };
  },
  the_same_list_again_tints_nothing() {
    lib.show();
    lib.update(event([{ at: AT, score: 0.3 }]));
    lib.update(event([{ at: AT, score: 0.3 }]));
    return { isNew: rows()[0].isNew };
  },
  auto_closes_after_a_minute_and_removes_the_rows() {
    lib.show();
    lib.update(event([{ at: AT, score: 0.3, media: true }]));
    advance(59_999);
    const before = lib.isOpen();
    advance(1);
    const fading = { open: lib.isOpen(), on: on(), closes };
    advance(300);
    return { before, fading, rows: list.children.length, text: texts(list), limits: limits.textContent, closes };
  },
  close_button_tells_the_backend_and_a_backend_close_does_not() {
    lib.show();
    head.children[1].listeners.click();
    const byButton = { open: lib.isOpen(), closes };
    lib.show();
    lib.hide(false);
    lib.hide(true);  // already shut: nothing to tell
    advance(300);
    return { byButton, open: lib.isOpen(), closes, rows: list.children.length, timers: timers.length };
  },
  reopening_during_the_fade_keeps_the_new_rows() {
    lib.show();
    lib.update(event([{ at: AT, score: 0.3 }]));
    lib.hide(false);
    advance(100);
    lib.show();
    lib.update(event([{ at: AT - 5, score: 0.25 }]));
    advance(300);
    return { open: lib.isOpen(), rows: rows().map((r) => r.score) };
  },
  clock_is_local_hh_mm_ss() {
    return { at: window.ArvexGatePanel.clock(AT), midnight: window.ArvexGatePanel.clock(Date.UTC(2026, 0, 1, 0, 0, 5) / 1000) };
  },
};

process.stdout.write(JSON.stringify(scenarios[process.argv[3]]()));
