"use strict";
/* ARVEX HQ "The office over time", part 1 of 3 (#1712): the charts, the Melbourne clock, buckets and ticks. No state.
 * hq-range-plots.js and hq-range.js load after it and take what they need from globalThis.HQ_RANGE_PARTS, so every
 * function keeps its own body. hq-range.js has the page's notes (#1233).
 */
(function () {
  const MEL = "Australia/Melbourne", MIN = 60e3, HOUR = 60 * MIN, DAY = 24 * HOUR;
  const SIZES = [15 * MIN, 30 * MIN, HOUR, 3 * HOUR, 6 * HOUR, 12 * HOUR, DAY];
  const KINDS = ["Building", "Checking", "Planning"], C = ["#7cc4ff", "#9be28b", "#ffb86b"], CRIT = "#ff7a8a";
  const TRENDS = [
    { title: "PRs opened and merged", how: "Each point counts PRs in that stretch of time. Merged = finished code that joined ARVEX.", kind: "events",
      series: [{ key: "pr_opened", name: "Opened", color: C[0], cover: "prs" }, { key: "pr_merged", name: "Merged", color: C[1], cover: "prs" }] },
    { title: "Tickets opened and done", how: "New tickets against tickets finished. Done above opened means the to-do list is shrinking.", kind: "events",
      series: [{ key: "ticket_opened", name: "Opened", color: C[0], cover: "tickets" }, { key: "ticket_done", name: "Done", color: C[1], cover: "tickets" }] },
    { title: "AI jobs finished, by kind of work", how: "Building = developers writing code. Checking = reviewers and testers. Planning = planners and managers.", kind: "jobs", field: 0,
      series: KINDS.map((k, i) => ({ key: k, name: k, color: C[i], cover: "jobs" })) },
    { title: "Claude cost, by kind of work", how: "Estimated Claude use in US dollars, as if paid per use. Building should be the biggest line.", kind: "jobs", field: 1, money: true,
      series: KINDS.map((k, i) => ({ key: k, name: k, color: C[i], cover: "jobs" })) },
    { title: "AI workers busy at that moment", how: "The most AI workers busy at once in each stretch. Grey bands = office paused.", kind: "snap",
      series: [{ key: "building", name: "Building", color: C[0] }, { key: "checking", name: "Checking", color: C[1] }, { key: "planning", name: "Planning", color: C[2] }] },
    { title: "Open work waiting", how: "The most open tickets and PRs in each stretch. Stuck = failed or blocked tickets. Falling lines mean the office is catching up.", kind: "snap",
      series: [{ key: "open_tickets", name: "Open tickets", color: C[0] }, { key: "open_prs", name: "Open PRs", color: C[1] }, { key: "stuck", name: "Stuck tickets", color: C[2] }] },
    { title: "PRs and tickets with failed runs", how: "How many PRs or tickets had a failed check or AI job, each counted once per 15 minutes. One PR can fail many runs. Most fix themselves on retry; a tall spike is worth a look.", kind: "failed",
      series: [{ key: "failed", name: "Failed", color: CRIT, cover: "failed" }] },
  ];
  const ESC = { "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" };
  const esc = v => String(v === null || v === undefined ? "" : v).replace(/[&<>"']/g, c => ESC[c]);
  const num = v => { const n = Number(v); return Number.isFinite(n) ? n : 0; };
  const money = v => "$" + (Math.round(num(v) * 100) / 100).toFixed(2);
  const niceStep = mx => { const raw = mx / 4, p = Math.pow(10, Math.floor(Math.log10(raw || 1))), m = raw / p; return (m <= 1 ? 1 : m <= 2 ? 2 : m <= 5 ? 5 : 10) * p; };

  // Melbourne wall clock for any moment, whatever time zone the phone is in.
  const melFmt = new Intl.DateTimeFormat("en-AU", { timeZone: MEL, hourCycle: "h23", year: "numeric", month: "2-digit", day: "2-digit",
    hour: "2-digit", minute: "2-digit", second: "2-digit", weekday: "short" });
  const MONTHS = ["Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec"];
  function wall(ms) {
    const p = Object.fromEntries(melFmt.formatToParts(new Date(ms)).map(x => [x.type, x.value]));
    return { y: +p.year, mo: +p.month, d: +p.day, h: +p.hour % 24, mi: +p.minute, s: +p.second, wd: p.weekday };
  }
  function melOffset(ms) { const w = wall(ms); return Date.UTC(w.y, w.mo - 1, w.d, w.h, w.mi, w.s) - Math.floor(ms / 1000) * 1000; }
  // Bucket edges on the Melbourne clock: hours on the hour, days at midnight.
  const align = (t, size) => { const off = melOffset(t); return Math.floor((t + off) / size) * size - off; };
  const hm = w => `${w.h % 12 || 12}${w.mi ? ":" + String(w.mi).padStart(2, "0") : ""}${w.h < 12 ? "am" : "pm"}`;
  const dayName = w => `${w.wd} ${w.d} ${MONTHS[w.mo - 1]}`;
  const when2 = ms => { const w = wall(ms); return `${dayName(w)}, ${hm(w)}`; };
  const toInput = ms => { const w = wall(ms), z = n => String(n).padStart(2, "0"); return `${w.y}-${z(w.mo)}-${z(w.d)}T${z(w.h)}:${z(w.mi)}`; };
  function fromInput(v) {
    const guess = Date.parse(v + ":00Z");
    if (!Number.isFinite(guess)) return NaN;
    return guess - melOffset(guess - melOffset(guess));
  }

  function prepHistory(h) {
    const ms = s => Date.parse(s);
    const ev = h.events || {}, out = { ev: {}, jobs: [], failed: [], failedRuns: [], releases: [], covers: {}, snaps: [] };
    for (const k of ["pr_opened", "pr_merged", "ticket_opened", "ticket_done"]) out.ev[k] = Object.values(ev[k] || {}).map(ms).filter(Number.isFinite).sort((a, b) => a - b);
    for (const [k, kinds] of Object.entries(ev.jobs || {})) for (const [g, v] of Object.entries(kinds || {})) out.jobs.push([ms(k), g, num(v && v[0]), num(v && v[1])]);
    for (const [k, v] of Object.entries(ev.failed || {})) out.failed.push([ms(k), num(v)]);
    for (const [k, v] of Object.entries(ev.failed_runs || {})) out.failedRuns.push([ms(k), num(v)]);
    out.releases = Object.entries(ev.releases || {}).map(([tag, t]) => [tag, ms(t)]).filter(r => Number.isFinite(r[1]));
    for (const [k, v] of Object.entries(h.covers || {})) out.covers[k] = ms(v);
    out.snaps = (h.snapshots || []).map(s => ({ ...s, ms: ms(s.t) })).filter(s => Number.isFinite(s.ms)).sort((a, b) => a.ms - b.ms);
    const firsts = [...Object.values(out.covers), out.snaps.length ? out.snaps[0].ms : Infinity].filter(Number.isFinite);
    out.start = Math.min(Date.now() - DAY, Math.max(Date.now() - 30 * DAY, Math.min(...firsts, Date.now())));
    return out;
  }

  // The buckets for a range: about 24 to 60 of them, the smallest size that fits.
  function bucketsFor(from, to) {
    const size = SIZES.find(s => (to - from) / s <= 60) || DAY;
    const b0 = align(from, size);
    return { size, b0, n: Math.max(1, Math.ceil((to - b0) / size)), to };
  }

  // Labels at the very edges hang inwards, so none is cut off.
  const anchor = (px, left, right) => px > right - 24 ? "end" : px < left + 24 ? "start" : "middle";
  function ticks(from, to, width) {
    const steps = [HOUR, 2 * HOUR, 3 * HOUR, 6 * HOUR, 12 * HOUR, DAY, 2 * DAY, 7 * DAY];
    const step = steps.find(s => (to - from) / s <= Math.max(2, width / 75)) || 7 * DAY;
    const out = [];
    // Each next tick is "a step and a half on, rounded down to the step", so it stays on the Melbourne clock
    // across a daylight-saving change, when a day is 23 or 25 hours.
    for (let t = align(from, Math.min(step, DAY)); t <= to && out.length < 40; t = align(t + step + Math.min(step, DAY) / 2, Math.min(step, DAY))) {
      if (t < from) continue;
      const w = wall(t);
      out.push({ t, label: step >= DAY || (w.h === 0 && w.mi === 0) ? `${w.wd} ${w.d}` : hm(w) });
    }
    return out;
  }

  const $ = id => document.getElementById(id);

  function nearest(pts, t) {
    let best = null;
    for (const p of pts) if (p.v !== null && (best === null || Math.abs(p.t - t) < Math.abs(best.t - t))) best = p;
    return best;
  }

  globalThis.HQ_RANGE_PARTS = { MIN, HOUR, DAY, SIZES, C, TRENDS, esc, num, money, niceStep, wall, align, hm, dayName, when2, toInput,
    fromInput, prepHistory, bucketsFor, anchor, ticks, $, nearest };
})();
