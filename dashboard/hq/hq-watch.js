// The bug watch dashboard (#1372): the one renderer behind HQ's WATCH tab and the standalone bug-watch-full.html.
// Both pages pass in the feed from scripts/bug_watch_feed.py (office/bugs/events.json), so they show the same sections
// and the same numbers. A new section goes here, never on one page; tests/test_hq_watch.py fails if the two differ.
// Nothing here is made up: what the feed doesn't have shows as a dash or a plain sentence.
// Split in four (#1712): hq-watch-base.js, hq-watch-sections.js and hq-watch-charts.js load first; this file puts the
// page together.
"use strict";
(function () {
  const { SECTIONS, banner, statusLine, section, healthTiles, vitalsBody, moneyBody, speedBody, hearingBody, deepBody, tickets,
    problemsBody, paintCharts } = globalThis.BugWatchParts;

  // The office health check (#1527): the page the Delivery Lead writes on the office PC (office/guards.html, from
  // scripts/office-pc/guard_status.py), shown as it is. It has its own green/red rows, 24 hour and 7 day history
  // and a red banner when the office guard stops, so nothing is copied here that could drift from it.
  // render() never rebuilds it (see there), and it's lazy so the browser can wait until WATCH is open.
  const OFFICE_HEALTH = '<h2>Office health check</h2><div class="bw-status">Are the office guards working? Green is fine, '
    + 'red needs a look. Pick the last 24 hours or 7 days to see when each one was down.</div>'
    + '<iframe class="bw-health" src="../office/guards.html" title="Office health check" loading="lazy"></iframe>';

  // the whole dashboard, as HTML; canvases are filled in by paint()
  function html(F, bugs, nowMs, opt = {}) {
    // The bug watch comes first: on a phone the tall health frame took the whole screen and caught the scroll,
    // so the bug watch under it could not be reached (12 Nov).
    return '<div class="bw"><div class="bw-main">' + body(F, bugs, nowMs, opt) + '</div>' + OFFICE_HEALTH + '</div>';
  }

  // the bug watch above the health check: the part render() rebuilds
  function body(F, bugs, nowMs, opt = {}) {
    const b = banner(F, nowMs, opt);
    return '<h2>ARVEX bug watch</h2><div id="bw-status" class="bw-status">' + statusLine(F, nowMs) + '</div>'
      + section("state", "", '<div id="bw-state" class="' + b.cls + '" style="border-left-color:' + b.color + '">' + b.html + '</div>')
      + section("health", "", healthTiles(F, nowMs))
      + '<div id="lv-host"></div>' // the live mic and echo chart (hq-levels.js, #923) fills this in
      + section("vitals", "", vitalsBody(F))
      + section("money", "what ARVEX's answers cost on your API key", moneyBody(F))
      + section("speed", "seconds from when you stop talking to when it starts speaking", speedBody(F))
      + section("hearing", "how well ARVEX heard your words today", hearingBody(F))
      + section("deep", "patterns across today", deepBody())
      + section("problems", "what went wrong in the last 24 hours and what was filed", problemsBody(F, bugs || tickets(null, null)));
  }

  // fills the canvases, but only when the feed or the size changed; a hidden tab has no size and waits for the next tick
  function paint(root, F, nowMs) {
    const first = root.querySelector("#c-vitals");
    if (!first || !first.clientWidth) return;
    const key = (F && F.beat) + "|" + first.clientWidth;
    if (root.bwPainted === key) return;
    root.bwPainted = key;
    paintCharts(id => root.querySelector("#" + id), F, nowMs);
  }

  // draws the page into root; the scrolling lists stay where they were. Once drawn, only the bug watch is rebuilt:
  // a new health frame would load again and lose the history Dilshan picked and the place scrolled to, every minute
  function render(root, F, bugs, nowMs, opt) {
    const lists = [...root.querySelectorAll(".bw-scroll")].map(e => e.scrollTop), main = root.querySelector(".bw-main");
    if (main && root.querySelector(".bw-health")) main.innerHTML = body(F, bugs, nowMs, opt);
    else root.innerHTML = html(F, bugs, nowMs, opt);
    root.querySelectorAll(".bw-scroll").forEach((e, i) => { e.scrollTop = lists[i] || 0; });
    root.bwPainted = "";
    paint(root, F, nowMs);
  }

  // once a second: the feed's age moves on, and the charts follow a new size
  function tick(root, F, nowMs, opt) {
    const b = banner(F, nowMs, opt), el = root.querySelector("#bw-state"), line = root.querySelector("#bw-status");
    if (el && el.innerHTML !== b.html) { el.className = b.cls; el.style.borderLeftColor = b.color; el.innerHTML = b.html; }
    if (line) line.innerHTML = statusLine(F, nowMs);
    paint(root, F, nowMs);
  }

  globalThis.BugWatch = { SECTIONS, POLL_MS: 60e3, banner, html, tickets, render, tick };
})();
