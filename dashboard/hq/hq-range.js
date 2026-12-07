"use strict";
/* ARVEX HQ: "The office over time" with one shared time range (#1233), ported from the old /office/ live page
 * (dashboard/index.html) so HQ keeps what that page had. Presets, From/To boxes, drag sideways on any chart or on
 * the whole-history strip to zoom, Reset or double-tap to go back, hover values that move together on every chart,
 * release markers, a plain-words summary and a table. Reads the same ../office/history.json HQ already loads.
 *
 * hq.js calls HQ_RANGE.render(host, history) with the raw history.json object; everything else lives here.
 * Every value from the data goes through esc() or num(). No outside requests.
 * Split in three (#1712): hq-range-base.js and hq-range-plots.js load first; this file keeps the state.
 */
(function () {
  const K = globalThis.HQ_RANGE_PARTS;
  const { MIN, HOUR, DAY, TRENDS, esc, num, money, niceStep, toInput, fromInput, prepHistory, bucketsFor, ticks, anchor, when2, $,
    wireBrush, hoverAll, tip, drawOverview, table } = K;
  const PRESETS = [["6h", "6 hours", 6 * HOUR], ["24h", "24 hours", DAY], ["3d", "3 days", 3 * DAY], ["7d", "7 days", 7 * DAY], ["30d", "30 days", 30 * DAY]];

  let HIST = null, histFor = null, host = null, trendState = [];
  let range = { preset: localPreset(), from: 0, to: 0 };

  function localPreset() { try { const p = localStorage.getItem("arvex-range"); return PRESETS.some(x => x[0] === p) ? p : "24h"; } catch (e) { return "24h"; } }

  function currentRange() {
    const now = Date.now();
    if (range.preset !== "zoom") { const p = PRESETS.find(x => x[0] === range.preset) || PRESETS[1]; return { from: now - p[2], to: now }; }
    return { from: range.from, to: Math.min(range.to, now) };
  }
  function setRange(from, to) {
    if (to - from < 30 * MIN) { const mid = (from + to) / 2; from = mid - 15 * MIN; to = mid + 15 * MIN; }
    range = { preset: "zoom", from: Math.max(from, Date.now() - 30 * DAY), to: Math.min(to, Date.now()) };
    draw();
  }
  function setPreset(key) {
    range = { preset: key, from: 0, to: 0 };
    try { localStorage.setItem("arvex-range", key); } catch (e) { /* private window */ }
    draw();
  }

  function seriesData(spec, B) {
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
      const c = HIST.covers[s.cover] || 0;
      const pts = vals.map((v, i) => {
        const a = B.b0 + i * B.size, e = Math.min(a + B.size, B.to);
        return { t: (a + e) / 2, a, e: a + B.size, v: a + B.size <= c ? null : spec.money ? Math.round(v * 100) / 100 : v };
      });
      return { ...s, pts, total: pts.reduce((sum, p) => sum + (p.v || 0), 0) };
    });
  }

  function shell() {
    host.innerHTML = '<div class="hr-ranges" id="hr-ranges" role="group" aria-label="Time range"></div>'
      + '<div class="hr-custom"><label>From <input type="datetime-local" id="hr-from"></label><label>To <input type="datetime-local" id="hr-to"></label>'
      + '<button class="chipb" id="hr-apply" type="button">SHOW</button></div>'
      + '<div class="hr-card"><b>Whole history</b><p class="hr-how">AI jobs over every day HQ has kept (up to 30 days). The blue box is the range shown below; drag here to pick another.</p><div id="hr-overview"></div></div>'
      + '<div class="hr-plain" id="hr-plain"></div>'
      + '<p class="hr-how">Drag sideways across any chart to zoom into that stretch. Double-tap a chart or press RESET to go back. All charts share one range, in Melbourne time.</p>'
      + '<div class="grid2" id="hr-charts"></div>'
      + '<details class="hr-table"><summary>Show these numbers as a table</summary><div id="hr-tablewrap"></div></details>';
    $("hr-apply").onclick = () => {
      const a = fromInput($("hr-from").value), b = fromInput($("hr-to").value);
      if (Number.isFinite(a) && Number.isFinite(b) && b > a) setRange(a, b);
    };
  }

  function draw() {
    if (!host || !$("hr-ranges")) return;
    $("hr-ranges").innerHTML = PRESETS.map(p => `<button class="chipb${range.preset === p[0] ? " on" : ""}" type="button" data-r="${p[0]}" aria-pressed="${range.preset === p[0]}">LAST ${p[1].toUpperCase()}</button>`).join("")
      + (range.preset === "zoom" ? '<button class="chipb on" type="button" aria-pressed="true" data-r="zoom">YOUR PICK ✓</button><button class="chipb" type="button" id="hr-reset">RESET</button>' : "");
    $("hr-ranges").querySelectorAll("[data-r]").forEach(b => { if (b.dataset.r !== "zoom") b.onclick = () => setPreset(b.dataset.r); });
    if ($("hr-reset")) $("hr-reset").onclick = () => setPreset(localPreset());
    const { from, to } = currentRange();
    if (document.activeElement !== $("hr-from") && document.activeElement !== $("hr-to")) { $("hr-from").value = toInput(from); $("hr-to").value = toInput(to); }
    const B = bucketsFor(from, to), dom = { from: B.b0, to: B.to }, charts = $("hr-charts");
    charts.innerHTML = "";
    trendState = TRENDS.map(spec => {
      const card = document.createElement("div");
      card.className = "hr-card";
      charts.appendChild(card);
      const data = seriesData(spec, B), fmt = spec.money ? money : v => String(v), totalLabel = spec.kind === "snap" ? "most" : "total";
      card.innerHTML = `<b>${esc(spec.title)}</b><p class="hr-how">${esc(spec.how)}</p>`
        + `<div class="hr-legend">${data.map(s => `<span><i style="background:${s.color}"></i>${esc(s.name)} <b>${s.total === null ? "–" : esc(fmt(s.total))}</b> <em>${totalLabel}</em></span>`).join("")}</div><div class="hr-plot"></div>`;
      const st = { spec, data, B, dom, el: card.querySelector(".hr-plot"), fmt };
      const firstCover = Math.max(...spec.series.map(s => s.cover ? HIST.covers[s.cover] || 0 : (HIST.snaps[0] || { ms: 0 }).ms));
      if (firstCover > dom.from + B.size) card.insertAdjacentHTML("beforeend", `<p class="hr-how">Records start ${esc(when2(firstCover))}; the line is empty before that.</p>`);
      return st;
    });
    trendState.forEach(drawTrend);  // after every card is in the grid, so each knows its real width
    drawOverview(from, to);
    summary(B);
    table(B);
  }

  function drawTrend(st) {
    const { el, data, dom } = st;
    const W = Math.max(280, el.clientWidth || 520), H = 170, L = 40, R = 8, T = 16, Bm = 22;
    let max = Math.max(st.spec.money ? 1 : 2, ...data.flatMap(s => s.pts.map(p => p.v || 0)));
    const step = niceStep(max); max = Math.ceil(max / step) * step;
    const x = t => L + (W - L - R) * (t - dom.from) / (dom.to - dom.from || 1), y = v => T + (H - T - Bm) * (1 - v / max);
    let g = "", pauseStart = null;
    // Paused stretches, from the snapshots, as grey bands behind everything.
    HIST.snaps.forEach((s, i) => {
      if (s.paused && pauseStart === null) pauseStart = s.ms;
      if (pauseStart !== null && (!s.paused || i === HIST.snaps.length - 1)) {
        const a = Math.max(pauseStart, dom.from), b = Math.min(s.ms, dom.to);
        if (b > a) g += `<rect class="hr-pause" x="${x(a)}" y="${T}" width="${x(b) - x(a)}" height="${H - T - Bm}"/>`;
        pauseStart = null;
      }
    });
    for (let v = 0; v <= max + 1e-9; v += step) g += `<line class="hr-grid" x1="${L}" x2="${W - R}" y1="${y(v)}" y2="${y(v)}"/><text x="${L - 6}" y="${y(v) + 4}" text-anchor="end">${st.spec.money ? "$" + Math.round(v) : +v.toFixed(2)}</text>`;
    ticks(dom.from, dom.to, W - L - R).forEach(tk => { g += `<text x="${x(tk.t)}" y="${H - 6}" text-anchor="${anchor(x(tk.t), L, W - R)}">${esc(tk.label)}</text>`; });
    HIST.releases.forEach(([tag, t]) => { if (t >= dom.from && t <= dom.to) g += `<line class="hr-rel" x1="${x(t)}" x2="${x(t)}" y1="${T - 4}" y2="${H - Bm}"/><text class="hr-rel-l" x="${x(t) + 3}" y="${T - 5}">${esc(tag)}</text>`; });
    g += `<line class="hr-base" x1="${L}" x2="${W - R}" y1="${y(0)}" y2="${y(0)}"/>`;
    data.forEach(s => {
      let d = "", pen = false;
      s.pts.forEach((p, i) => {
        if (p.v === null) { pen = false; return; }
        d += `${pen ? "L" : "M"}${x(p.t).toFixed(1)},${y(p.v).toFixed(1)}`;
        if (!pen && !(s.pts[i + 1] && s.pts[i + 1].v !== null)) g += `<circle cx="${x(p.t)}" cy="${y(p.v)}" r="3" fill="${s.color}"/>`;
        pen = true;
      });
      g += `<path d="${d}" fill="none" stroke="${s.color}" stroke-width="2" stroke-linejoin="round" stroke-linecap="round"/>`;
    });
    g += `<g class="hr-hover" style="display:none"><line class="hr-xhair" y1="${T}" y2="${H - Bm}"/>${data.map(s => `<circle r="4" fill="${s.color}" stroke="#12122e" stroke-width="2"/>`).join("")}</g>`;
    g += `<rect class="hr-brush" y="${T}" height="${H - T - Bm}" width="0" style="display:none"/>`;
    g += `<rect x="${L}" y="0" width="${W - L - R}" height="${H}" fill="transparent"/>`;
    el.innerHTML = `<svg class="hr-svg" viewBox="0 0 ${W} ${H}" role="img" aria-label="${esc(st.spec.title)} over time. The table below the charts has the numbers.">${g}</svg>`;
    Object.assign(st, { W, H, L, R, x, y, svg: el.querySelector("svg") });
    wireBrush(st.svg, st, (a, b) => setRange(a, b), (t, e) => hoverAll(t, e, st));
    st.svg.addEventListener("pointerleave", () => { trendState.forEach(o => o.svg && (o.svg.querySelector(".hr-hover").style.display = "none")); tip(null); });
    st.svg.addEventListener("dblclick", () => setPreset(localPreset()));
  }

  function summary(B) {
    const count = (arr, from, to) => arr.filter(t => t >= from && t <= to).length;
    const from = B.b0, to = B.to;
    const jobs = HIST.jobs.filter(j => j[0] >= from && j[0] <= to);
    const total = jobs.reduce((a, j) => a + j[2], 0), usd = jobs.reduce((a, j) => a + j[3], 0);
    const build = jobs.filter(j => j[1] === "Building").reduce((a, j) => a + j[2], 0);
    const fails = HIST.failed.filter(f => f[0] >= from && f[0] <= to).reduce((a, f) => a + f[1], 0);
    const runs = HIST.failedRuns.filter(f => f[0] >= from && f[0] <= to).reduce((a, f) => a + f[1], 0);
    const snaps = HIST.snaps.filter(s => s.ms >= from && s.ms <= to);
    const busiest = snaps.reduce((m, s) => Math.max(m, num(s.building) + num(s.checking) + num(s.planning)), 0);
    const rel = HIST.releases.filter(r => r[1] >= from && r[1] <= to).map(r => r[0]);
    const endLabel = to >= Date.now() - 2 * MIN ? "now" : when2(to);
    $("hr-plain").innerHTML = `<b>In plain words: ${esc(when2(from))} to ${esc(endLabel)}</b> `
      + `${count(HIST.ev.pr_merged, from, to)} PRs merged and ${count(HIST.ev.ticket_done, from, to)} tickets done. `
      + `The AI workers finished ${total} jobs${total ? ` (${Math.round(100 * build / total)}% building code)` : ""}, about ${esc(money(usd))} of Claude. `
      + `${fails} PR or ticket failure${fails === 1 ? "" : "s"}${runs ? ` (${runs} failed run${runs === 1 ? "" : "s"})` : ""}.` + (snaps.length ? ` At the busiest moment ${busiest} AI worker${busiest === 1 ? " was" : "s were"} busy.` : "")
      + (rel.length ? ` Released: ${esc(rel.join(", "))}.` : "");
  }

  // hq.js: render(host element, raw history.json). Rebuilds the shell when the CHARTS tab was redrawn.
  function render(el, h) {
    if (!el || !h) return;
    if (h !== histFor) { HIST = prepHistory(h); histFor = h; }
    if (host !== el || !$("hr-ranges")) { host = el; shell(); }
    draw();
  }
  addEventListener("resize", () => { if (host && host.isConnected && host.offsetParent !== null) draw(); });
  // hq-range-plots.js reads the history and the charts' state live, and calls back for a new range
  Object.defineProperties(K, { HIST: { get: () => HIST }, trendState: { get: () => trendState } });
  Object.assign(K, { setRange, setPreset, localPreset });
  globalThis.HQ_RANGE = { render, PRESETS, bucketsFor, setRange, setPreset, currentRange };
})();
