"use strict";

function drawTrend(st) {
  const { el, data, dom } = st;
  const W = Math.max(280, el.clientWidth || 520), H = 170, L = 40, R = 8, T = 14, Bm = 22;
  let max = Math.max(st.spec.money ? 1 : 2, ...data.flatMap(s => s.pts.map(p => p.v || 0)));
  const step = niceStep(max); max = Math.ceil(max / step) * step;
  const x = t => L + (W - L - R) * (t - dom.from) / (dom.to - dom.from || 1), y = v => T + (H - T - Bm) * (1 - v / max);
  let g = "";
  // Paused stretches, from the snapshots, as grey bands behind everything.
  let pauseStart = null;
  HIST.snaps.forEach((s, i) => {
    if (s.paused && pauseStart === null) pauseStart = s.ms;
    if (pauseStart !== null && (!s.paused || i === HIST.snaps.length - 1)) {
      const a = Math.max(pauseStart, dom.from), b = Math.min(s.ms, dom.to);
      if (b > a) g += `<rect class="pause" x="${x(a)}" y="${T}" width="${x(b) - x(a)}" height="${H - T - Bm}"/>`;
      pauseStart = null;
    }
  });
  for (let v = 0; v <= max + 1e-9; v += step) g += `<line class="gridline" x1="${L}" x2="${W - R}" y1="${y(v)}" y2="${y(v)}"/><text x="${L - 6}" y="${y(v) + 4}" text-anchor="end">${st.spec.money ? "$" + Math.round(v) : v}</text>`;
  ticks(dom.from, dom.to, W - L - R).forEach(tk => { g += `<text x="${x(tk.t)}" y="${H - 6}" text-anchor="${anchor(x(tk.t), L, W - R)}">${esc(tk.label)}</text>`; });
  HIST.releases.forEach(([tag, t]) => { if (t >= dom.from && t <= dom.to) g += `<line class="rel" x1="${x(t)}" x2="${x(t)}" y1="${T - 4}" y2="${H - Bm}"/><text class="rel-l" x="${x(t) + 3}" y="${T - 4}">🚀 ${esc(tag)}</text>`; });
  g += `<line class="base" x1="${L}" x2="${W - R}" y1="${y(0)}" y2="${y(0)}"/>`;
  data.forEach(s => {
    let d = "", pen = false;
    s.pts.forEach((p, i) => {
      if (p.v === null) { pen = false; return; }
      d += `${pen ? "L" : "M"}${x(p.t).toFixed(1)},${y(p.v).toFixed(1)}`;
      const lone = !pen && !(s.pts[i + 1] && s.pts[i + 1].v !== null);
      if (lone) g += `<circle cx="${x(p.t)}" cy="${y(p.v)}" r="3" fill="${s.color}"/>`;
      pen = true;
    });
    g += `<path d="${d}" fill="none" stroke="${s.color}" stroke-width="2" stroke-linejoin="round" stroke-linecap="round"/>`;
  });
  g += `<g class="hover" style="display:none"><line class="xhair" y1="${T}" y2="${H - Bm}"/>${data.map(s => `<circle r="4" fill="${s.color}" stroke="var(--surface)" stroke-width="2"/>`).join("")}</g>`;
  g += `<rect class="brush" y="${T}" height="${H - T - Bm}" width="0" style="display:none"/>`;
  g += `<rect class="hit" x="${L}" y="0" width="${W - L - R}" height="${H}" fill="transparent"/>`;
  el.innerHTML = `<svg data-tip="" class="chart trendsvg" viewBox="0 0 ${W} ${H}" role="img" aria-label="${esc(st.spec.title)} over time. The table below the charts has the numbers.">${g}</svg>`;
  Object.assign(st, { W, H, L, R, x, y, svg: el.querySelector("svg") });
  wireBrush(st.svg, st, (a, b) => setRange(a, b), (t, e) => hoverAll(t, e, st));
  st.svg.addEventListener("pointerleave", () => { trendState.forEach(o => o.svg && (o.svg.querySelector(".hover").style.display = "none")); hideTip(); });
  st.svg.addEventListener("dblclick", () => setPreset(localPreset()));
}

// Drag sideways to pick a range; a tap or plain hover shows the numbers.
function wireBrush(svg, geo, onPick, onHover) {
  const brush = svg.querySelector(".brush, .drag");
  let start = null, moved = false, lastTap = 0;
  const toX = e => { const r = svg.getBoundingClientRect(); return Math.max(geo.L, Math.min(geo.W - geo.R, (e.clientX - r.left) * geo.W / r.width)); };
  const toT = px => geo.dom.from + (px - geo.L) / (geo.W - geo.L - geo.R) * (geo.dom.to - geo.dom.from);
  svg.addEventListener("pointerdown", e => {
    if (e.button) return;
    start = toX(e); moved = false;
    try { svg.setPointerCapture(e.pointerId); } catch (err) { /* old browser */ }
    if (onHover) onHover(toT(start), e);
  });
  svg.addEventListener("pointermove", e => {
    const px = toX(e);
    if (start !== null && Math.abs(px - start) > 8) {
      moved = true;
      brush.style.display = "";
      brush.setAttribute("x", Math.min(px, start)); brush.setAttribute("width", Math.abs(px - start));
      hideTip();
    } else if (onHover && !moved) onHover(toT(px), e);
  });
  const end = e => {
    if (start === null) return;
    const px = toX(e), s0 = start; start = null;
    brush.style.display = "none";
    if (moved) { const a = toT(Math.min(px, s0)), b = toT(Math.max(px, s0)); onPick(a, b); return; }
    // Double-tap on a phone (dblclick doesn't fire for touch everywhere).
    if (e.pointerType === "touch" && Date.now() - lastTap < 350 && geo.spec) setPreset(localPreset());
    lastTap = Date.now();
  };
  svg.addEventListener("pointerup", end);
  svg.addEventListener("pointercancel", () => { start = null; brush.style.display = "none"; });
}

function nearest(pts, t) {
  let best = null;
  for (const p of pts) if (p.v !== null && (best === null || Math.abs(p.t - t) < Math.abs(best.t - t))) best = p;
  return best;
}
function hoverAll(t, e, here) {
  trendState.forEach(st => {
    const h = st.svg && st.svg.querySelector(".hover");
    if (!h) return;
    const ref = st.data[0] && (st.data[0].pts.find(p => t >= p.a && t < p.e) || nearest(st.data[0].pts, t));
    if (!ref) { h.style.display = "none"; return; }
    h.style.display = "";
    const px = st.x(ref.t);
    h.querySelector("line").setAttribute("x1", px); h.querySelector("line").setAttribute("x2", px);
    const lines = [];
    st.data.forEach((s, i) => {
      const p = s.pts.find(q => q.t === ref.t);
      const c = h.querySelectorAll("circle")[i];
      if (p && p.v !== null) { c.style.display = ""; c.setAttribute("cx", px); c.setAttribute("cy", st.y(p.v)); lines.push(`${st.fmt(p.v)}  ${s.name}${st.spec.kind === "snap" ? " (most at once)" : ""}`); }
      else { c.style.display = "none"; lines.push(`no record  ${s.name}`); }
    });
    if (st === here) {
      const label = st.B.size >= DAY ? dayName(wall(ref.a)) : `${when2(ref.a)} – ${hm(wall(ref.e))}${ref.e > Date.now() ? " (still counting)" : ""}`;
      const rel = HIST.releases.filter(r => r[1] >= ref.a && r[1] < ref.e).map(r => `🚀 Release ${r[0]}`);
      showTip(e, [label, ...lines, ...rel].join("\n"));
    }
  });
}

function drawOverview(from, to) {
  const el = $("overview"), now = Date.now(), dom = { from: HIST.start, to: now };
  const W = Math.max(280, el.clientWidth || 640), H = 64, L = 8, R = 8, T = 6, Bm = 18;
  const size = SIZES.find(s => (now - dom.from) / s <= 120) || DAY;
  const b0 = align(dom.from, size), n = Math.ceil((now - b0) / size), vals = new Array(n).fill(0);
  HIST.jobs.forEach(j => { const i = Math.floor((j[0] - b0) / size); if (i >= 0 && i < n) vals[i] += j[2]; });
  const max = Math.max(1, ...vals);
  const x = t => L + (W - L - R) * (t - dom.from) / (now - dom.from || 1), y = v => T + (H - T - Bm) * (1 - v / max);
  let d = `M${x(Math.max(b0, dom.from))},${y(0)}`;
  vals.forEach((v, i) => { d += `L${x(Math.max(dom.from, b0 + (i + 0.5) * size)).toFixed(1)},${y(v).toFixed(1)}`; });
  d += `L${x(now)},${y(0)}Z`;
  let g = `<path d="${d}" fill="var(--s1)" fill-opacity=".35" stroke="var(--s1)" stroke-width="1.5"/>`;
  ticks(dom.from, now, W - L - R).forEach(tk => { g += `<text x="${x(tk.t)}" y="${H - 4}" text-anchor="${anchor(x(tk.t), L, W - R)}">${esc(tk.label)}</text>`; });
  g += `<line class="base" x1="${L}" x2="${W - R}" y1="${y(0)}" y2="${y(0)}"/>`;
  const a = x(Math.max(from, dom.from)), b = x(Math.min(to, now));
  g += `<rect class="window" x="${a}" y="${T - 2}" width="${Math.max(3, b - a)}" height="${H - T - Bm + 4}" rx="3"/>`;
  g += `<rect class="drag brush" y="${T}" height="${H - T - Bm}" width="0" style="display:none"/><rect x="${L}" y="0" width="${W - L - R}" height="${H}" fill="transparent"/>`;
  el.innerHTML = `<svg data-tip="" class="chart trendsvg" viewBox="0 0 ${W} ${H}" role="img" aria-label="All AI jobs over the whole history, with the chosen range boxed">${g}</svg>`;
  // spec: null = no double-tap reset here; the strip is for picking, Reset sits above it.
  wireBrush(el.querySelector("svg"), { W, L, R, dom, spec: null }, (s, e) => setRange(s, e), null);
}

function trendSummary(B) {
  const sum = (arr, from, to) => arr.filter(t => t >= from && t <= to).length;
  const from = B.b0, to = B.to;
  const jobs = HIST.jobs.filter(j => j[0] >= from && j[0] <= to);
  const total = jobs.reduce((a, j) => a + j[2], 0), usd = jobs.reduce((a, j) => a + j[3], 0);
  const build = jobs.filter(j => j[1] === "Building").reduce((a, j) => a + j[2], 0);
  const fails = HIST.failed.filter(f => f[0] >= from && f[0] <= to).reduce((a, f) => a + f[1], 0);
  const snaps = HIST.snaps.filter(s => s.ms >= from && s.ms <= to);
  const busiest = snaps.reduce((m, s) => Math.max(m, num(s.building) + num(s.checking) + num(s.planning)), 0);
  const rel = HIST.releases.filter(r => r[1] >= from && r[1] <= to).map(r => r[0]);
  const endLabel = to >= Date.now() - 2 * MIN ? "now" : when2(to);
  $("trendPlain").innerHTML = `<b>In plain words: ${esc(when2(from))} to ${esc(endLabel)}</b>`
    + `${sum(HIST.ev.pr_merged, from, to)} PRs merged and ${sum(HIST.ev.ticket_done, from, to)} tickets done. `
    + `The AI workers finished ${total} jobs${total ? ` (${Math.round(100 * build / total)}% building code)` : ""}, about ${money(usd)} of Claude. `
    + `${fails} failed job${fails === 1 ? "" : "s"}.` + (snaps.length ? ` At the busiest moment ${busiest} AI worker${busiest === 1 ? " was" : "s were"} busy.` : "")
    + (rel.length ? ` Released: ${esc(rel.join(", "))}.` : "");
}

function trendTable(B) {
  const byKey = Object.fromEntries(trendState.filter(s => s.spec.kind !== "snap").map(s => [s.spec.title, s]));
  const cols = [["PRs opened", TRENDS[0], 0], ["PRs merged", TRENDS[0], 1], ["Tickets opened", TRENDS[1], 0], ["Tickets done", TRENDS[1], 1],
    ["AI jobs", TRENDS[2], -1], ["Cost", TRENDS[3], -1], ["Failed", TRENDS[6], 0]];
  const cell = (spec, k, i) => {
    const st = byKey[spec.title]; if (!st) return "";
    const vs = k < 0 ? st.data.map(s => s.pts[i].v) : [st.data[k].pts[i].v];
    if (vs.every(v => v === null)) return "–";
    const v = vs.reduce((a, b) => a + (b || 0), 0);
    return spec.money ? money(Math.round(v * 100) / 100) : v;
  };
  let rows = "";
  for (let i = B.n - 1; i >= 0; i--) {
    const a = B.b0 + i * B.size;
    rows += `<tr><td>${esc(B.size >= DAY ? dayName(wall(a)) : when2(a))}</td>${cols.map(c => `<td class="num">${cell(c[1], c[2], i)}</td>`).join("")}</tr>`;
  }
  $("trendTable").innerHTML = `<table><thead><tr><th>From (Melbourne)</th>${cols.map(c => `<th class="num">${c[0]}</th>`).join("")}</tr></thead><tbody>${rows}</tbody></table>`;
}

$("rangeApply").onclick = () => {
  const a = fromInput($("rangeFrom").value), b = fromInput($("rangeTo").value);
  if (Number.isFinite(a) && Number.isFinite(b) && b > a) setRange(a, b);
};
