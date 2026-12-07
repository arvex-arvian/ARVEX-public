// The bug watch dashboard, part 1 of 4 (#1712): colours, states, plain-words helpers, reading the feed, the banner and
// the small HTML pieces. hq-watch-sections.js, hq-watch-charts.js and hq-watch.js load after it and take what they need
// from globalThis.BugWatchParts, so every function keeps its own body. hq-watch.js has the page's notes (#1372).
"use strict";
(function () {
  const COL = { text: "#f4efff", muted: "#8d8bb8", cyan: "#3fd4ff", violet: "#b79cff", green: "#4ade80", amber: "#ffb86b",
    red: "#ff5a6a", grey: "#88aaaa", asleep: "#6f8090", veil: "rgba(20,12,28,.74)" };
  const STALE_MIN = 5, LAST_TURNS = 20;
  const STATE = {  // colour and plain words for each state
    Asleep: [COL.asleep, "Asleep", "face closed, waiting for \"ARVEX\" or the hotkey"],
    Awake: [COL.green, "Awake", "face open, ready for you"],
    Listening: [COL.cyan, "Listening", "you cut in, so it's hearing you"],
    Checking: [COL.amber, "Checking", "asked \"Did you mean…?\""],
    Speaking: [COL.violet, "Speaking", "answering you"],
    Starting: [COL.cyan, "Starting", "loading speech and the face"],
    Closed: [COL.red, "Closed", "ARVEX isn't running"],
  };
  const SECTIONS = [["state", ""], ["health", ""], ["vitals", ""], ["money", "Claude API money"],
    ["speed", "How fast ARVEX answers"], ["hearing", "Hearing you"], ["deep", "Deep dive"], ["problems", "Problems"]];

  const ESC = { "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" };
  const esc = v => String(v === null || v === undefined ? "" : v).replace(/[&<>"']/g, c => ESC[c]);
  const num = n => (Number.isFinite(Number(n)) ? Number(n) : 0);
  const given = v => v !== null && v !== undefined && v !== "" && Number.isFinite(Number(v));
  const rows = a => (Array.isArray(a) ? a.filter(Array.isArray) : []);
  const objs = a => (Array.isArray(a) ? a.filter(x => x && typeof x === "object") : []);
  const avg = a => (a.length ? a.reduce((x, y) => x + y, 0) / a.length : null);
  const fx = (v, d = 1, u = "") => (given(v) ? Number(v).toFixed(d) + u : "–");
  const usd = v => (given(v) ? "US$" + (Number(v) < 1 ? Number(v).toFixed(3) : Number(v).toFixed(2)) : "–");
  const hm = d => (d.getHours() % 12 || 12) + ":" + String(d.getMinutes()).padStart(2, "0") + (d.getHours() < 12 ? " am" : " pm");
  const when = sec => hm(new Date(num(sec) * 1000));
  const ago = m => (m === null ? "unknown" : m < 1 ? "just now" : m < 60 ? m + " min ago" : Math.floor(m / 60) + " h " + (m % 60) + " min ago");
  const hourName = h => (h % 12 || 12) + (h < 12 ? "am" : "pm");
  const feedAge = (F, nowMs) => (F && given(F.beat) && Number(F.beat) > 0 ? Math.max(0, Math.round((nowMs - Number(F.beat) * 1000) / 60000)) : null);
  const isLive = (F, nowMs) => { const a = feedAge(F, nowMs); return a !== null && a <= STALE_MIN; };

  function label(kind) {
    const k = String(kind || "");
    if (k.startsWith("HEARD")) return ["Did you mean, again", COL.amber];
    if (k.startsWith("SELF")) return ["Self cut-off", COL.amber];
    if (k.startsWith("NO REPLY")) return ["No reply", COL.red];
    if (k.startsWith("SLOW")) return ["Slow", COL.amber];
    if (k.startsWith("FACE")) return ["Face closed", COL.red];
    if (k === "CRASH") return ["Crash", COL.red];
    if (k === "ERROR") return ["Error", COL.red];
    if (k === "WARNING") return ["Warning", COL.amber];
    return ["Event", COL.cyan];
  }
  const logText = l => String(l || "").replace(/\d{4}-\d\d-\d\d \d\d:\d\d:\d\d,\d{3}\s+[A-Z]+\s+[\w.]+:\s*/, "");

  // Everything the sections need from one feed. Answers typed or tapped have no wait to measure, so they don't count here.
  function read(F) {
    const h = (F && F.health) || {}, m = (F && F.metrics) || {}, sp = (F && F.spend) || {};
    return { h, m, sp, c: m.count || {}, hasSpend: !!(F && F.spend), vit: rows(h.vitals), states: rows(m.states),
      turns: rows(m.turns).filter(t => !t[4]), heard: rows(m.heard), barge: rows(m.barge), voice: rows(m.voice), tok: rows(m.tokens),
      series: rows(sp.series), events: objs(F && F.events), threshold: num(m.threshold) || 0.45 };
  }

  function banner(F, nowMs, opt = {}) {
    if (!F) return { cls: "bw-state", color: COL.red, html: '<i></i><b>No feed</b><span>' + (opt.tried === false ? "Loading the bug watch feed…"
      : "Can't read the bug watch feed (office/bugs/events.json). Start scripts/bug_watch_feed.py on the PC.") + '</span>' };
    const age = feedAge(F, nowMs), { h, m, states } = read(F);
    if (!isLive(F, nowMs)) return { cls: "bw-state", color: COL.red, html: '<i></i><b>Feed stopped</b><span>Feed stopped at ' + esc(when(F.beat))
      + ' (' + esc(ago(age)) + '). The numbers below are from then. Restart scripts/bug_watch_feed.py on the PC.</span>' };
    // the feed reads only today's lines of arvex.log, which rotates at 1 MB, so it can have no state
    // after midnight or a rotation: say only what the feed saw, not that nothing happened today
    const key = h.running ? String(m.state || "") : "Closed";
    const [color, name, what] = !key ? [COL.green, "Running", "no wake, sleep or answer in the current log yet"]
      : Object.prototype.hasOwnProperty.call(STATE, key) ? STATE[key] : [COL.muted, key, ""];
    const since = states.slice(-1)[0], words = [what, since ? "since " + when(since[0]) : "", "feed updated " + ago(age)].filter(Boolean);
    return { cls: "bw-state" + (h.running ? " ok" : ""), color, html: '<i style="background:' + color + '"></i><b style="color:' + color + '">'
      + esc(name) + '</b><span>' + esc(words.join(" · ")) + '</span>' };
  }
  const statusLine = (F, nowMs) => (F
    ? '<i style="background:' + (isLive(F, nowMs) ? COL.green : COL.red) + '"></i>' + (isLive(F, nowMs) ? "Watching live" : "Watch stopped")
      + " · the feed writes once a minute · this page checks every minute · today's numbers"
    : '<i style="background:' + COL.red + '"></i>Waiting for the bug watch feed (scripts/bug_watch_feed.py)');

  const tile = (l, v, s, cls) => '<div class="bw-tile" data-tile="' + esc(l) + '"><span>' + esc(l) + '</span><b' + (cls ? ' class="' + cls + '"' : "")
    + '>' + v + '</b><small>' + esc(s) + '</small></div>';
  const tiles = list => '<div class="bw-tiles">' + list.join("") + '</div>';
  const legend = list => '<div class="bw-legend">' + list.map(([n, c]) => '<span><i style="background:' + c + '"></i>' + esc(n) + '</span>').join("") + '</div>';
  const chart = (id, title, now, under) => '<div class="bw-card" data-chart="' + id + '"><h4><span>' + esc(title) + '</span><b>' + esc(now || "") + '</b></h4><canvas id="'
    + id + '"></canvas>' + (under || "") + '</div>';
  const note = t => '<div class="bw-note">' + esc(t) + '</div>';
  const section = (key, sub, body) => { const title = SECTIONS.find(s => s[0] === key)[1];
    return '<section data-section="' + key + '">' + (title ? '<h3>' + esc(title) + (sub ? '<small>' + esc(sub) + '</small>' : "") + '</h3>' : "") + body + '</section>'; };
  const lastOf = (a, f) => (a.length ? f(a[a.length - 1]) : "");
  const level = (v, warn, bad) => (v > bad ? "bad" : v > warn ? "warn" : "");

  globalThis.BugWatchParts = { COL, STATE, SECTIONS, LAST_TURNS, esc, num, given, rows, objs, avg, fx, usd, when, ago, hourName,
    label, logText, read, banner, statusLine, tile, tiles, legend, chart, note, section, lastOf, level };
})();
