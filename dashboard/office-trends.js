"use strict";

// ---- The office over time: history.json (30 days, built up by each publish) drawn as line charts that
// share one time range. Presets, a custom from/to, or drag across any chart to zoom.
const MEL = "Australia/Melbourne", MIN = 60e3, HOUR = 60 * MIN, DAY = 24 * HOUR;
const PRESETS = [["6h", "6 hours", 6 * HOUR], ["24h", "24 hours", DAY], ["3d", "3 days", 3 * DAY], ["7d", "7 days", 7 * DAY], ["30d", "30 days", 30 * DAY]];
const SIZES = [15 * MIN, 30 * MIN, HOUR, 3 * HOUR, 6 * HOUR, 12 * HOUR, DAY];
const KINDS = ["Building", "Checking", "Planning"];
const TRENDS = [
  { title: "PRs opened and merged", how: "Each point counts PRs in that stretch of time. Merged = finished code that joined ARVEX.", kind: "events",
    series: [{ key: "pr_opened", name: "Opened", color: "var(--s1)", cover: "prs" }, { key: "pr_merged", name: "Merged", color: "var(--s2)", cover: "prs" }] },
  { title: "Tickets opened and done", how: "New tickets against tickets finished. Done above opened means the to-do list is shrinking.", kind: "events",
    series: [{ key: "ticket_opened", name: "Opened", color: "var(--s1)", cover: "tickets" }, { key: "ticket_done", name: "Done", color: "var(--s2)", cover: "tickets" }] },
  { title: "AI jobs finished, by kind of work", how: "Building = developers writing code. Checking = reviewers and testers. Planning = planners and managers.", kind: "jobs", field: 0,
    series: KINDS.map((k, i) => ({ key: k, name: k, color: `var(--s${i + 1})`, cover: "jobs" })) },
  { title: "Claude cost, by kind of work", how: "Estimated Claude use in US dollars, as if paid per use. Building should be the biggest line.", kind: "jobs", field: 1, money: true,
    series: KINDS.map((k, i) => ({ key: k, name: k, color: `var(--s${i + 1})`, cover: "jobs" })) },
  { title: "AI workers busy at that moment", how: "The most AI workers busy at once in each stretch (the dashboard looks every ~10 minutes). Grey bands = office paused.", kind: "snap",
    series: [{ key: "building", name: "Building", color: "var(--s1)" }, { key: "checking", name: "Checking", color: "var(--s2)" }, { key: "planning", name: "Planning", color: "var(--s3)" }] },
  { title: "Open work waiting", how: "The most open tickets and PRs in each stretch. Stuck = tickets that failed or are blocked. Falling lines mean the office is catching up.", kind: "snap",
    series: [{ key: "open_tickets", name: "Open tickets", color: "var(--s1)" }, { key: "open_prs", name: "Open PRs", color: "var(--s2)" }, { key: "stuck", name: "Stuck tickets", color: "var(--s3)" }] },
  { title: "⚠ Failed jobs", how: "Failed checks or AI jobs, counted once per PR or ticket. Most fix themselves on retry; a tall spike is worth a look.", kind: "failed",
    series: [{ key: "failed", name: "Failed", color: "var(--crit)", cover: "failed" }] },
];
let HIST = null, histFor = "", trendState = [];
let range = { preset: "24h", from: 0, to: 0 };
try { const saved = localStorage.getItem("arvex-range"); if (PRESETS.some(p => p[0] === saved)) range.preset = saved; } catch (e) { /* private window */ }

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
  const ev = h.events || {}, out = { ev: {}, jobs: [], failed: [], releases: [], covers: {}, snaps: [] };
  for (const k of ["pr_opened", "pr_merged", "ticket_opened", "ticket_done"]) out.ev[k] = Object.values(ev[k] || {}).map(ms).filter(Number.isFinite).sort((a, b) => a - b);
  for (const [k, kinds] of Object.entries(ev.jobs || {})) for (const [g, v] of Object.entries(kinds || {})) out.jobs.push([ms(k), g, num(v[0]), num(v[1])]);
  for (const [k, v] of Object.entries(ev.failed || {})) out.failed.push([ms(k), num(v)]);
  out.releases = Object.entries(ev.releases || {}).map(([tag, t]) => [tag, ms(t)]).filter(r => Number.isFinite(r[1]));
  for (const [k, v] of Object.entries(h.covers || {})) out.covers[k] = ms(v);
  out.snaps = (h.snapshots || []).map(s => ({ ...s, ms: ms(s.t) })).filter(s => Number.isFinite(s.ms)).sort((a, b) => a.ms - b.ms);
  const firsts = [...Object.values(out.covers), out.snaps.length ? out.snaps[0].ms : Infinity].filter(Number.isFinite);
  out.start = Math.min(Date.now() - DAY, Math.max(Date.now() - 30 * DAY, Math.min(...firsts, Date.now())));
  return out;
}

async function loadHistory() {
  if (window.OFFICE_SNAPSHOT || !DATA || histFor === DATA.generated_at) return;
  try {
    HIST = prepHistory(await fetchJson("history.json", !HIST));
    histFor = DATA.generated_at;
  } catch (e) { /* first publish not out yet: keep what we have */ }
  renderTrends();
}

function currentRange() {
  const now = Date.now();
  if (range.preset !== "zoom") { const p = PRESETS.find(x => x[0] === range.preset) || PRESETS[1]; return { from: now - p[2], to: now }; }
  return { from: range.from, to: Math.min(range.to, now) };
}
function setRange(from, to) {
  if (to - from < 30 * MIN) { const mid = (from + to) / 2; from = mid - 15 * MIN; to = mid + 15 * MIN; }
  range = { preset: "zoom", from: Math.max(from, Date.now() - 30 * DAY), to: Math.min(to, Date.now()) };
  renderTrends();
}
function setPreset(key) {
  range = { preset: key, from: 0, to: 0 };
  try { localStorage.setItem("arvex-range", key); } catch (e) { /* private window */ }
  renderTrends();
}

// The buckets for a range: about 24 to 60 of them, the smallest size that fits.
function bucketsFor(from, to) {
  const size = SIZES.find(s => (to - from) / s <= 60) || DAY;
  const b0 = align(from, size);
  return { size, b0, n: Math.max(1, Math.ceil((to - b0) / size)), to };
}

function seriesData(spec, B) {
  const cover = k => (HIST.covers[k] || 0);
  return spec.series.map(s => {
    const vals = new Array(B.n).fill(spec.kind === "snap" ? null : 0);
    const bucket = t => { const i = Math.floor((t - B.b0) / B.size); return i >= 0 && i < B.n && t <= B.to ? i : -1; };
    if (spec.kind === "snap") {
      // The most at any one moment in each stretch; a stretch with no look at all stays empty.
      HIST.snaps.forEach(snap => { const i = bucket(snap.ms); if (i >= 0) vals[i] = Math.max(vals[i] ?? 0, num(snap[s.key])); });
      const pts = vals.map((v, i) => ({ t: Math.min(B.b0 + (i + 0.5) * B.size, (B.b0 + i * B.size + B.to) / 2), a: B.b0 + i * B.size, e: B.b0 + (i + 1) * B.size, v }));
      const seen = vals.filter(v => v !== null);
      return { ...s, pts, total: seen.length ? Math.max(...seen) : null };
    }
    const add = (t, v) => { const i = bucket(t); if (i >= 0) vals[i] += v; };
    if (spec.kind === "events") HIST.ev[s.key].forEach(t => add(t, 1));
    else if (spec.kind === "jobs") HIST.jobs.forEach(j => { if (j[1] === s.key) add(j[0], j[2 + spec.field]); });
    else HIST.failed.forEach(f => add(f[0], f[1]));
    const c = cover(s.cover);
    const pts = vals.map((v, i) => {
      const a = B.b0 + i * B.size, e = Math.min(a + B.size, B.to);
      return { t: (a + e) / 2, a, e: a + B.size, v: a + B.size <= c ? null : spec.money ? Math.round(v * 100) / 100 : v };
    });
    return { ...s, pts, total: pts.reduce((sum, p) => sum + (p.v || 0), 0) };
  });
}

// Labels at the very edges hang inwards, so none is cut off.
const anchor = (px, left, right) => px > right - 24 ? "end" : px < left + 24 ? "start" : "middle";
function ticks(from, to, width) {
  const steps = [HOUR, 2 * HOUR, 3 * HOUR, 6 * HOUR, 12 * HOUR, DAY, 2 * DAY, 7 * DAY];
  const step = steps.find(s => (to - from) / s <= Math.max(2, width / 75)) || 7 * DAY;
  const out = [];
  // Each next tick is "a step and a half on, rounded down to the step", so it lands on the Melbourne
  // clock even across a daylight-saving change, when a day is 23 or 25 hours.
  for (let t = align(from, Math.min(step, DAY)); t <= to && out.length < 40; t = align(t + step + Math.min(step, DAY) / 2, Math.min(step, DAY))) {
    if (t < from) continue;
    const w = wall(t);
    out.push({ t, label: step >= DAY || (w.h === 0 && w.mi === 0) ? `${w.wd} ${w.d}` : hm(w) });
  }
  return out;
}

function renderTrends() {
  const host = $("trendCharts");
  if (!host) return;
  $("ranges").innerHTML = PRESETS.map(p => `<button class="chip" type="button" data-r="${p[0]}" aria-pressed="${range.preset === p[0]}">Last ${p[1]}</button>`).join("")
    + (range.preset === "zoom" ? `<button class="chip" type="button" aria-pressed="true" data-r="zoom">Your pick ✓</button><button class="btn" type="button" id="rangeReset">Reset</button>` : "");
  $("ranges").querySelectorAll("[data-r]").forEach(b => { if (b.dataset.r !== "zoom") b.onclick = () => setPreset(b.dataset.r); });
  if ($("rangeReset")) $("rangeReset").onclick = () => setPreset(localPreset());
  if (!HIST) { $("trendPlain").innerHTML = `<b>In plain words</b>The history starts with the next update (every 10 minutes), then grows by itself up to 30 days.`; return; }
  const { from, to } = currentRange();
  if (document.activeElement !== $("rangeFrom") && document.activeElement !== $("rangeTo")) { $("rangeFrom").value = toInput(from); $("rangeTo").value = toInput(to); }
  const B = bucketsFor(from, to);
  const dom = { from: B.b0, to: B.to };
  host.innerHTML = "";
  trendState = TRENDS.map(spec => {
    const card = document.createElement("div");
    card.className = "card";
    host.appendChild(card);
    const data = seriesData(spec, B);
    const fmt = spec.money ? money : v => String(v);
    const totalLabel = spec.kind === "snap" ? "most" : "total";
    card.innerHTML = `<b>${esc(spec.title)}</b><p class="how" style="margin:2px 0 6px">${esc(spec.how)}</p>
      <div class="legend">${data.map(s => `<span><i class="line" style="background:${s.color}"></i>${esc(s.name)} <b>${s.total === null ? "–" : fmt(spec.money ? Math.round(s.total * 100) / 100 : s.total)}</b> <span style="color:var(--muted)">${totalLabel}</span></span>`).join("")}</div><div class="plot"></div>`;
    const st = { spec, data, B, dom, el: card.querySelector(".plot"), fmt, card };
    const firstCover = Math.max(...spec.series.map(s => s.cover ? HIST.covers[s.cover] || 0 : (HIST.snaps[0] || { ms: 0 }).ms));
    if (firstCover > dom.from + B.size) card.insertAdjacentHTML("beforeend", `<p class="trend-note">Records start ${esc(when2(firstCover))}; the line is empty before that.</p>`);
    return st;
  });
  trendState.forEach(drawTrend);  // after every card is in the grid, so each knows its real width
  drawOverview(from, to);
  trendSummary(B);
  trendTable(B);
}
function localPreset() { try { const p = localStorage.getItem("arvex-range"); return PRESETS.some(x => x[0] === p) ? p : "24h"; } catch (e) { return "24h"; } }
