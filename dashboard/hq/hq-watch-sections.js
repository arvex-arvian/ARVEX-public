// The bug watch dashboard, part 2 of 4 (#1712): the HTML of each section. Loads after hq-watch-base.js.
"use strict";
(function () {
  const { COL, LAST_TURNS, esc, num, given, rows, objs, avg, fx, usd, when, ago, label, logText, read, tile, tiles, legend, chart,
    note, lastOf, level } = globalThis.BugWatchParts;

  function healthTiles(F, nowMs) {
    const names = ["ARVEX", "Face", "Phone app", "Echo cancelling", "Memory free", "CPU"];
    if (!F) return tiles(names.map(n => tile(n, "–", "no feed")));
    const { h, m, c, vit } = read(F), lv = vit.slice(-1)[0], up = h.running && given(m.started_at);
    const off = "–";
    return tiles([
      tile("ARVEX", h.running ? "Running" : "Closed", (up ? "up " + Math.round((nowMs / 1000 - num(m.started_at)) / 60) + " min · " : "") + num(c.starts) + " starts today", h.running ? "good" : "bad"),
      tile("Face", !h.running ? off : m.face ? "Open" : "Asleep", num(c.wakes) + " wakes, " + num(c.sleeps) + " sleeps today", !h.running ? "" : m.face ? "good" : "warn"),
      tile("Phone app", !h.running ? off : m.phone ? "Connected" : "Off", "link to your iPhone", h.running && m.phone ? "good" : "dim"),
      tile("Echo cancelling", !h.running ? off : m.echo_on === false ? "Off" : m.echo_on ? "On" : off,
        m.echo_on === false ? "lost the PC sound; restart to fix" : given(m.echo_delay) ? "delay " + num(m.echo_delay) + " ms" : "stops ARVEX hearing itself",
        !h.running ? "" : m.echo_on === false ? "bad" : m.echo_on ? "good" : ""),
      tile("Memory free", given(h.ram_free_gb) ? fx(h.ram_free_gb, 1, " GB") : off, given(h.ram_total_gb) ? "of " + num(h.ram_total_gb) + " GB" : "",
        given(h.ram_free_gb) ? (num(h.ram_free_gb) < 2 ? "bad" : num(h.ram_free_gb) < 4 ? "warn" : "") : ""),
      tile("CPU", given(h.cpu) ? Math.round(num(h.cpu)) + "%" : off, lv ? "ARVEX itself " + num(lv[3]) + "%" : "whole PC", level(num(h.cpu), 60, 85)),
    ]);
  }

  function vitalsBody(F) {
    const { vit } = read(F), lv = vit.slice(-1)[0];
    const span = vit.length > 1 ? Math.round((num(lv[0]) - num(vit[0][0])) / 60) : 0;
    return chart("c-vitals", "Live vitals, every minute", lv ? "PC " + Math.round(num(lv[1])) + "% · ARVEX " + num(lv[3]) + "% · " + num(lv[2]) + " GB free" : "",
      legend([["PC CPU %", COL.cyan], ["ARVEX CPU %", COL.violet], ["Free memory (GB, right scale)", COL.green]])
      + note((vit.length ? vit.length + " readings over " + ago(span).replace(" ago", "").replace("just now", "under a minute") : "No readings yet") + " · the shaded band shows what ARVEX was doing"));
  }

  function moneyBody(F) {
    const { sp, hasSpend } = read(F), left = given(sp.left), pct = left && num(sp.start) ? num(sp.left) / num(sp.start) : 1;
    return tiles([
      tile("Credit left", left ? "US$" + num(sp.left).toFixed(2) : "Tell me your balance", left ? "of US$" + num(sp.start).toFixed(2) + " you told me" : "the API can't report it",
        left ? (pct < 0.1 ? "bad" : pct < 0.25 ? "warn" : "good") : "small"),
      tile("Spent today", hasSpend ? usd(sp.today) : "–", num(sp.answers_today) + " answers"),
      tile("Spent this month", hasSpend ? usd(sp.month) : "–", "all API answers"),
      tile("Per answer", num(sp.answers_today) ? usd(num(sp.today) / num(sp.answers_today)) : "–", "average today"),
    ]) + chart("c-money", "Money spent so far today", hasSpend ? usd(sp.today) + " today" : "no usage ledger", note("The line climbs a little with each answer. Steeper means spending faster."));
  }

  function speedBody(F) {
    const { c, turns, tok } = read(F), last = turns.slice(-10), wait = avg(last.map(t => num(t[3])));
    const timed = last.filter(t => given(t[1]));  // the log can say "text -": no hearing time to count, not 0 s
    const slow = turns.reduce((a, t) => (!a || num(t[3]) > num(a[3]) ? t : a), null);
    const sum = tok.reduce((a, t) => a + num(t[1]) + num(t[2]) + num(t[3]), 0), reused = sum ? Math.round(tok.reduce((a, t) => a + num(t[1]), 0) / sum * 100) + "%" : "–";
    const share = t => { const all = num(t[1]) + num(t[2]) + num(t[3]); return all ? Math.round(num(t[1]) / all * 100) : 0; };
    return tiles([
      tile("Usual wait", fx(wait, 1, " s"), "last 10 answers · good is under 4 s", wait === null ? "" : level(wait, 4, 6)),
      tile("Hearing your words", fx(avg(timed.map(t => num(t[1]))), 1, " s"), "part of the wait"),
      tile("Thinking", fx(avg(timed.map(t => num(t[2]) - num(t[1]))), 1, " s"), "part of the wait"),
      tile("Longest wait today", slow ? fx(slow[3], 1, " s") : "–", slow ? "at " + when(slow[0]) : ""),
      tile("Answers today", F ? String(num(c.spoken) + num(c.typed)) : "–", num(c.spoken) + " by voice, " + num(c.typed) + " typed or tapped"),
    ]) + '<div class="bw-grid">'
      + chart("c-turns", "How long each answer took", lastOf(turns, t => "last answer " + num(t[3]) + " s at " + when(t[0])),
        legend([["Hearing your words", COL.grey], ["Thinking", COL.violet], ["Getting the voice ready", COL.cyan], ["Red line: too slow", COL.red]])
        + note("One bar per answer, the last " + LAST_TURNS + ". Shorter is better. The number on top is the total wait."))
      + chart("c-cache", "Money saved on each answer", lastOf(tok, t => "last answer " + share(t) + "% reused"),
        legend([["Reused (cheap)", COL.green], ["Saved for next time", COL.amber], ["Brand new (full price)", COL.red]])
        + note("One bar per answer, the last " + LAST_TURNS + ". The % on top is how much Claude reused, so it cost less and came faster. Today: " + reused + " reused. Higher is better."))
      + '</div>';
  }

  function hearingBody(F) {
    const { m, c, heard, barge, voice, threshold } = read(F), spoken = num(c.spoken), rate = spoken ? heard.length / spoken : null, bg = rows(m.mic_bg).slice(-1)[0];
    return tiles([
      tile('"Did you mean…?" rate', rate === null ? "–" : Math.round(rate * 100) + "%", heard.length + " of " + spoken + " spoken turns · aim under 10%", rate === null ? "" : rate > 0.2 ? "bad" : rate > 0.1 ? "warn" : "good"),
      tile("Sureness when it asked", fx(avg(heard.map(x => num(x[1]))), 2), "asks below " + threshold.toFixed(2) + " · 1.00 is certain"),
      tile("Your answers", F ? num(c.corrected) + " / " + num(c.no) : "–", "corrected / said no"),
      tile("Room noise (mic)", bg ? num(bg[1]).toFixed(4) : "–", "quiet level at last start", bg ? (num(bg[1]) > 0.02 ? "warn" : "good") : ""),
      tile("Speech model", esc(m.whisper || "–"), "turns your voice into text", "small"),
    ]) + '<div class="bw-grid">'
      + chart("c-conf", "How sure it was, each time it asked", lastOf(heard, x => "last " + num(x[1]) + " at " + when(x[0])),
        legend([["Sureness", COL.amber], ["Asks below this", COL.green]]))
      + chart("c-barge", "Your voice vs ARVEX's own voice", lastOf(barge, x => "last: you " + num(x[1]) + ", echo " + num(x[3]) + " at " + when(x[0])),
        legend([["Mic (you)", COL.cyan], ["Needed", COL.green], ["ARVEX's echo", COL.red], ["Room", COL.muted]])
        + note("This only changes when you talk over ARVEX. Blue far above red means it was really you. Blue close to red means ARVEX may have heard itself."))
      + chart("c-voice", "Your voice per turn", "last " + voice.slice(-LAST_TURNS).length + " spoken turns",
        legend([["Mic peak", COL.cyan], ["Mic average", COL.green], ["Room", COL.amber], ["Sureness", COL.violet]])
        + note("Mic level and sureness, 0 to 1. No score shows as 0."))
      + '</div>';
  }

  const deepBody = () => '<div class="bw-grid">'
    + chart("d-hist", "How long answers usually take", "", note("How many answers fell in each wait time. Most bars on the left is good."))
    + chart("d-hour", 'Answers and "Did you mean" by hour', "", legend([["Answers", COL.cyan], ['"Did you mean…?"', COL.amber]]) + note("Hours with more amber had more mishears."))
    + chart("d-wait", "Usual wait by hour (seconds)", "", note("Average wait in each hour. A tall bar means that hour was slow, often because the PC was busy."))
    + chart("d-cost", "Where the money went today", "", note("Cost by kind of answer and model. The label shows how many answers and the total."))
    + chart("d-conf", "How sure ARVEX was (all checks today)", "", note('Each "Did you mean…?", grouped by sureness. All bars are below the line where it stops asking.'))
    + chart("d-prob", "Problems through the day", "", legend([["Errors and drops", COL.red], ["Glitches", COL.amber]]) + note("Per 15 minutes, last 4 hours."))
    + '</div>';

  // Open bug tickets from the office data; the old bug watch list (it stopped on 28 Oct) only when that isn't loaded.
  function tickets(data, list) {
    const open = data && Array.isArray(data.tickets);
    const bugs = open ? objs(data.tickets).filter(t => t.kind === "Bug").sort((a, b) => num(b.number) - num(a.number)).map(t => ({ n: t.number, title: t.title, at: t.updated || "", url: t.url }))
      : objs(list).slice().reverse();
    return { open, rows: bugs };
  }

  function problemsBody(F, bugs) {
    const { events } = read(F), counts = {};
    events.forEach(e => { const [n, col] = label(e.kind); counts[n] = counts[n] || [0, col]; counts[n][0]++; });
    const top = Math.max(1, ...Object.values(counts).map(v => v[0])), quiet = '<div class="bw-empty">' + (F ? "Nothing yet. All quiet." : "No feed") + '</div>';
    const kinds = Object.entries(counts).sort((a, b) => b[1][0] - a[1][0]).map(([n, [k, col]]) =>
      '<div class="bw-kind"><span>' + esc(n) + '</span><i style="width:' + k / top * 45 + '%;background:' + col + '"></i><em>' + k + '</em></div>').join("");
    const link = t => (/^https?:\/\//i.test(String(t.url || "")) ? '<a href="' + esc(t.url) + '" target="_blank" rel="noopener">#' + num(t.n) + '</a>' : '#' + num(t.n));
    const filed = bugs.rows.map(t => '<div class="bw-item"><b>' + link(t) + '</b> ' + esc(t.title) + (t.at ? '<small>' + esc(t.at) + '</small>' : "") + '</div>').join("");
    const live = events.slice(-40).reverse().map(e => { const [n, col] = label(e.kind);
      return '<div class="bw-item"><span class="bw-tag" style="background:' + col + '">' + esc(n) + '</span><small class="bw-in">' + esc(when(e.at)) + '</small><code>' + esc(logText(e.line)) + '</code></div>'; }).join("");
    return '<div class="bw-grid3">'
      + '<div class="bw-card" data-chart="kinds"><h4><span>By kind</span></h4>' + (kinds || quiet) + '</div>'
      + '<div class="bw-card" data-chart="tickets"><h4><span>' + (bugs.open ? "Open bug tickets" : "Old bug watch list (stopped 28 Oct)") + '</span></h4>' + note(bugs.rows.length ? (bugs.open ? "open bug tickets on Gitea, newest first" : "from the bug watch, newest first") : "none filed by the bug watch")
      + '<div class="bw-scroll">' + filed + '</div></div>'
      + '<div class="bw-card" data-chart="events"><h4><span>Live problems</span></h4><div class="bw-scroll">' + (live || quiet) + '</div></div></div>';
  }

  Object.assign(globalThis.BugWatchParts, { healthTiles, vitalsBody, moneyBody, speedBody, hearingBody, deepBody, tickets, problemsBody });
})();
