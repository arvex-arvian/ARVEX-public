// Drives web/alert-card.js, web/tv-strip.js and web/tv-board.js (#84) in node with a tiny fake DOM and a manual
// clock, and prints what happened as JSON. Used by tests/test_web_tv_board.py;
// usage: node tv_board_harness.js <alert-card.js> <tv-strip.js> <tv-board.js> <scenario>
"use strict";

class El {
  constructor(tag) {
    this.tag = tag; this.className = ""; this.children = []; this.attrs = {}; this.textContent = "";
    this.dataset = {}; this.hidden = false; this.parent = null; this.styles = {};
    const set = new Set();
    this.classList = {
      set, add: (...c) => c.forEach((x) => set.add(x)), remove: (...c) => c.forEach((x) => set.delete(x)),
      toggle: (c, on) => { if (on === undefined ? !set.has(c) : on) set.add(c); else set.delete(c); },
      contains: (c) => set.has(c) || this.className.split(" ").includes(c),
    };
    this.style = { setProperty: (k, v) => { this.styles[k] = v; } };
  }
  append(...kids) { for (const k of kids) { k.remove(); k.parent = this; this.children.push(k); } }
  prepend(...kids) { for (const k of kids.reverse()) { k.remove(); k.parent = this; this.children.unshift(k); } }
  replaceChildren(...kids) { this.children.forEach((k) => { k.parent = null; }); this.children = []; this.append(...kids); }
  remove() { if (this.parent) this.parent.children.splice(this.parent.children.indexOf(this), 1); this.parent = null; }
  setAttribute(k, v) { this.attrs[k] = v; }
}

// A manual clock: timers run only when the scenario moves time forward.
let now = Date.UTC(2026, 11, 3, 21, 4, 0);
let timers = [];
let nextId = 1;
globalThis.setTimeout = (fn, ms) => { const id = nextId++; timers.push({ id, at: now + Math.max(0, ms), fn }); return id; };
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
body.dataset.state = "thinking";
const doc = { body, createElement: (tag) => new El(tag) };
const scenario = process.argv[process.argv.length - 1];
for (const path of process.argv.slice(2, -1)) require(path);

const sent = [];
const board = window.ArvexTvBoard.create({ doc, send: (m) => sent.push(m) });
const [stack, strip] = body.children;
const find = (cls, el) => {
  if (el.className.split(" ").includes(cls)) return el;
  for (const kid of el.children) { const hit = find(cls, kid); if (hit) return hit; }
  return null;
};
const text = (cls, el) => { const hit = find(cls, el); return hit ? hit.textContent : null; };
const allText = (el) => [el.textContent, ...el.children.flatMap(allText)].filter(Boolean);
const at = () => Math.floor(now / 1000);
const time = (s) => new Date(s * 1000).toLocaleTimeString([], { hour: "2-digit", minute: "2-digit" });
const alert = (id, title, extra = {}) => ({ type: "alert", id, title, text: `${title} body`, at: at(), urgent: false,
                                             hold_s: 20, ...extra });
const view = (card) => ({
  id: null, title: text("alert-title", card), body: text("alert-body", card), time: text("alert-time", card),
  glyph: text("alert-glyph", card), tone: card.dataset.tone, full: card.classList.contains("full"),
  urgent: card.classList.contains("urgent"), private: card.classList.contains("private"),
  out: card.classList.contains("out"), dismissed: card.classList.contains("dismissed"), bar: !!find("alert-bar", card),
  hold: card.styles["--alert-hold"] || null, delay: card.styles["--alert-delay"] || null,
});
const cards = () => stack.children.map(view);
const lastLine = find("alert-last", strip);
const page = () => ({
  cards: cards(), last: lastLine.hidden ? null : lastLine.textContent, tv: body.classList.contains("tv"),
  alerting: body.classList.contains("alerting"), state: body.dataset.state, jobsOn: strip.classList.contains("jobs"),
  head: text("tvjob-head", strip),
  rows: find("tvjob-rows", strip).children.map((li) => [li.dataset.status, li.children[0].textContent, li.children[1].textContent]),
});
const out = { time: time(at()) };

const scenarios = {
  a_card_holds_twenty_seconds_then_collapses() {
    board.handle(alert("a1", "CI failed", { text: "arvex main: tests red" }));
    out.shown = page();
    advance(19900);
    out.before = page().cards.map((c) => c.out);
    advance(100);
    out.collapsing = page();
    advance(300);
    out.gone = page();
  },
  urgent_stays_until_dismissed() {
    board.handle(alert("u1", "Disk almost full", { urgent: true, hold_s: 0 }));
    advance(10 * 60 * 1000);
    out.later = page();
    board.handle({ type: "alert_dismiss", id: "nope" });
    out.wrongId = page().cards.length;
    board.handle({ type: "alert_dismiss", id: "u1" });
    out.dismissed = page();
  },
  at_most_three_and_an_urgent_card_is_kept() {
    board.handle(alert("u1", "Server down", { urgent: true, hold_s: 0 }));
    board.handle(alert("a2", "Reminder"));
    board.handle(alert("a3", "Build finished"));
    board.handle(alert("a4", "Backup done"));
    advance(300);
    out.page = page();
  },
  tones_and_glyphs() {
    board.handle(alert("a1", "Reminder"));
    board.handle(alert("a2", "Build finished"));
    board.handle(alert("a3", "CI failed"));
    board.handle(alert("a4", "Heads up", { urgent: true, hold_s: 0 }));  // pushes a1 out
    board.handle(alert("a5", "Tests failed", { tone: "good" }));  // a tone from the backend beats the words
    advance(300);
    out.cards = cards().map((c) => [c.title, c.tone, c.glyph]);
  },
  private_cards_have_no_title() {
    board.handle({ type: "alert", id: "p1", private: true, count: 1, at: at(), urgent: false });
    board.handle({ type: "alert", id: "p2", private: true, count: 3, at: at(), urgent: true });
    out.shown = page();
    advance(20300);
    out.after = page();
  },
  going_private_swaps_the_card_at_once() {
    board.handle(alert("a1", "Bank code"));
    board.handle({ type: "alert_dismiss", id: "a1" });  // the server: take it down, then send it again private
    board.handle({ type: "alert", id: "a1", private: true, count: 1, at: at(), urgent: false });
    out.page = page();
    out.texts = allText(stack).concat(allText(strip));
  },
  malformed_alerts_are_ignored() {
    for (const bad of [{ type: "alert" }, { type: "alert", id: 5, title: "x", text: "y", at: at() },
      { type: "alert", id: "a", title: "x", text: "y" }, { type: "alert", id: "a", text: "y", at: at() },
      { type: "alert", id: "", title: "x", text: "y", at: at() }, null]) board.handle(bad);
    out.page = page();
  },
  markup_is_shown_as_text() {
    board.handle(alert("a1", "<img src=x onerror=1>", { text: "<b>bold</b>" }));
    out.card = cards()[0];
  },
  a_card_from_a_reload_starts_part_way() {
    now += 999;  // `at` is whole seconds
    board.handle(alert("a1", "Reminder", { at: at() - 5 }));
    out.card = cards()[0];
    advance(13900);
    out.before = cards()[0].out;
    advance(200);  // 14.001 s left when it came
    out.out = cards()[0].out;
  },
  an_old_card_goes_straight_to_the_last_line() {
    out.oldTime = time(at() - 30);
    board.handle(alert("a1", "Reminder", { at: at() - 30 }));
    out.page = page();
  },
  the_a_key_sends_the_newest_id_only() {
    out.noCard = board.key({ key: "a" });
    board.handle(alert("a1", "One"));
    board.handle(alert("a2", "Two"));
    out.a = board.key({ key: "a" });
    out.shiftA = board.key({ key: "A" });
    out.other = board.key({ key: "y" });
    out.repeat = board.key({ key: "a", repeat: true });  // A held down: used, but nothing more is sent
    out.sent = sent;
    out.still = cards().length;  // the card waits for the server's alert_dismiss
  },
  a_dropped_link_collapses_every_card() {
    board.handle(alert("a1", "One", { urgent: true, hold_s: 0 }));
    board.handle(alert("a2", "Two"));
    board.handle({ type: "job", id: "j1", title: "the build", status: "running", running: 1 });
    out.tvBefore = body.classList.contains("tv");
    board.reset();
    advance(300);
    out.page = page();
    out.key = board.key({ key: "a" });  // no card left to dismiss
    out.sent = sent;
  },
  privacy_flips_with_no_card_up() {
    // The server tells the main face nothing when privacy flips with no card up, so the line never names the alert.
    out.oldTime = time(at() - 30);
    board.handle(alert("a1", "Bank code", { at: at() - 30 }));  // its hold is over: straight into the line
    out.old = page().last;
    board.handle(alert("a2", "CI failed"));
    advance(20300);  // held, then collapsed
    out.held = page().last;
    board.handle(alert("a3", "Disk full", { urgent: true, hold_s: 0 }));
    board.handle({ type: "alert_dismiss", id: "a3" });
    advance(300);
    out.page = page();
    out.texts = allText(stack).concat(allText(strip));
  },
  job_rows() {
    board.handle({ type: "job", id: "j1", title: "the tests", status: "running", running: 1 });
    board.handle({ type: "job", id: "j2", title: "the build", status: "running", running: 2 });
    board.handle({ type: "job", id: "j3", title: "the backup", status: "running", running: 3 });
    board.handle({ type: "job", id: "j4", title: "the lint", status: "running", running: 4 });
    out.four = page();
    board.handle({ type: "job", id: "j1", title: "the tests", status: "failed", running: 3 });
    board.handle({ type: "job", id: "j4", title: "the lint", status: "finished", running: 2 });
    board.handle({ type: "job", id: "j3", title: "the backup", status: "timed out", running: 1 });
    board.handle({ type: "job", id: "j2", title: "the build", status: "cancelled", running: 0 });
    out.done = page();
    board.handle({ type: "job", id: 7, title: "x", status: "running", running: 9 });
    board.handle({ type: "job", id: "j9", status: "running", running: 9 });
    out.bad = page().head;
    advance(20000);
    out.later = page();
  },
  side_screen() {
    const tv = (v, extra = {}) => ({ screen: 3, v, alerts: [], last: null, jobs: [], running: 0, ...extra });
    board.set(tv(1, { alerts: [alert("a1", "CI failed")] }), "2");  // another screen is the TV
    out.other = page();
    board.set(tv(1, { alerts: [alert("a1", "CI failed")], last: { title: "CI failed", at: at() },
      jobs: [{ id: "j2", title: "the build", status: "running", until: null },
             { id: "j1", title: "the tests", status: "finished", until: at() + 5 }], running: 1 }), "3");
    out.drawn = page();
    board.set(tv(1), "3");  // the same v again: nothing is redrawn
    out.sameV = page().cards.length;
    advance(5000);
    out.rowGone = page().rows;
    board.set(tv(2, { last: { title: "CI failed", at: at() - 5 }, running: 1,
      jobs: [{ id: "j2", title: "the build", status: "running", until: null }] }), "3");
    advance(300);
    out.taken = page();
    board.set(tv(3, { alerts: [alert("a2", "Reminder")] }), "3");  // `at` is 0.3 s ago: 19.7 s left
    advance(19800);
    out.selfHidden = page().cards.map((c) => c.out);
    board.set(null, "3");
    out.cleared = page();
  },
};

scenarios[scenario]();
process.stdout.write(JSON.stringify(out) + "\n", () => process.exit(0));
