"use strict";
/* ARVEX HQ "The office over time", part 2 of 3 (#1712): drag to pick a range, the hover values, the whole-history
 * strip and the table. Loads after hq-range-base.js. The history and the charts' state stay in hq-range.js, which puts
 * them, setRange, setPreset and localPreset on HQ_RANGE_PARTS when it loads; K.HIST and K.trendState read them live.
 */
(function () {
  const K = globalThis.HQ_RANGE_PARTS;
  const { DAY, SIZES, C, TRENDS, esc, money, wall, align, hm, dayName, when2, anchor, ticks, $, nearest } = K;
  const setRange = (a, b) => K.setRange(a, b), setPreset = key => K.setPreset(key), localPreset = () => K.localPreset();

  // Drag sideways to pick a range; a tap or plain hover shows the numbers.
  function wireBrush(svg, geo, onPick, onHover) {
    const brush = svg.querySelector(".hr-brush");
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
        tip(null);
      } else if (onHover && !moved) onHover(toT(px), e);
    });
    svg.addEventListener("pointerup", e => {
      if (start === null) return;
      const px = toX(e), s0 = start; start = null;
      brush.style.display = "none";
      if (moved) { onPick(toT(Math.min(px, s0)), toT(Math.max(px, s0))); return; }
      // Double-tap on a phone (dblclick doesn't fire for touch everywhere).
      if (e.pointerType === "touch" && Date.now() - lastTap < 350 && geo.spec) setPreset(localPreset());
      lastTap = Date.now();
    });
    svg.addEventListener("pointercancel", () => { start = null; brush.style.display = "none"; });
  }

  function hoverAll(t, e, here) {
    K.trendState.forEach(st => {
      const h = st.svg && st.svg.querySelector(".hr-hover");
      if (!h) return;
      const ref = st.data[0] && (st.data[0].pts.find(p => t >= p.a && t < p.e) || nearest(st.data[0].pts, t));
      if (!ref) { h.style.display = "none"; return; }
      h.style.display = "";
      const px = st.x(ref.t), lines = [];
      h.querySelector("line").setAttribute("x1", px); h.querySelector("line").setAttribute("x2", px);
      st.data.forEach((s, i) => {
        const p = s.pts.find(q => q.t === ref.t), c = h.querySelectorAll("circle")[i];
        if (p && p.v !== null) { c.style.display = ""; c.setAttribute("cx", px); c.setAttribute("cy", st.y(p.v)); lines.push(`${st.fmt(p.v)}  ${s.name}${st.spec.kind === "snap" ? " (most at once)" : ""}`); }
        else { c.style.display = "none"; lines.push(`no record  ${s.name}`); }
      });
      if (st === here) {
        const label = st.B.size >= DAY ? dayName(wall(ref.a)) : `${when2(ref.a)} – ${hm(wall(ref.e))}${ref.e > Date.now() ? " (still counting)" : ""}`;
        const rel = K.HIST.releases.filter(r => r[1] >= ref.a && r[1] < ref.e).map(r => `Release ${r[0]}`);
        tip(e, [label, ...lines, ...rel]);
      }
    });
  }
  let tipEl = null;
  function tip(e, lines) {
    if (!tipEl) { tipEl = document.createElement("div"); tipEl.className = "hr-tip"; document.body.appendChild(tipEl); }
    if (!e) { tipEl.style.display = "none"; return; }
    tipEl.textContent = lines.join("\n");
    tipEl.style.display = "block";
    const w = tipEl.offsetWidth, h = tipEl.offsetHeight;
    tipEl.style.left = Math.max(8, Math.min(innerWidth - w - 8, e.clientX + 14)) + "px";
    tipEl.style.top = Math.max(8, Math.min(innerHeight - h - 8, e.clientY - h - 10)) + "px";
  }

  function drawOverview(from, to) {
    const el = $("hr-overview"), now = Date.now(), dom = { from: K.HIST.start, to: now };
    const W = Math.max(280, el.clientWidth || 640), H = 64, L = 8, R = 8, T = 6, Bm = 18;
    const size = SIZES.find(s => (now - dom.from) / s <= 120) || DAY;
    const b0 = align(dom.from, size), n = Math.max(1, Math.ceil((now - b0) / size)), vals = new Array(n).fill(0);
    K.HIST.jobs.forEach(j => { const i = Math.floor((j[0] - b0) / size); if (i >= 0 && i < n) vals[i] += j[2]; });
    const max = Math.max(1, ...vals);
    const x = t => L + (W - L - R) * (t - dom.from) / (now - dom.from || 1), y = v => T + (H - T - Bm) * (1 - v / max);
    let d = `M${x(Math.max(b0, dom.from))},${y(0)}`;
    vals.forEach((v, i) => { d += `L${x(Math.max(dom.from, b0 + (i + 0.5) * size)).toFixed(1)},${y(v).toFixed(1)}`; });
    d += `L${x(now)},${y(0)}Z`;
    let g = `<path d="${d}" fill="${C[0]}" fill-opacity=".35" stroke="${C[0]}" stroke-width="1.5"/>`;
    ticks(dom.from, now, W - L - R).forEach(tk => { g += `<text x="${x(tk.t)}" y="${H - 4}" text-anchor="${anchor(x(tk.t), L, W - R)}">${esc(tk.label)}</text>`; });
    g += `<line class="hr-base" x1="${L}" x2="${W - R}" y1="${y(0)}" y2="${y(0)}"/>`;
    const a = x(Math.max(from, dom.from)), b = x(Math.min(to, now));
    g += `<rect class="hr-window" x="${a}" y="${T - 2}" width="${Math.max(3, b - a)}" height="${H - T - Bm + 4}" rx="3"/>`;
    g += `<rect class="hr-brush" y="${T}" height="${H - T - Bm}" width="0" style="display:none"/><rect x="${L}" y="0" width="${W - L - R}" height="${H}" fill="transparent"/>`;
    el.innerHTML = `<svg class="hr-svg" viewBox="0 0 ${W} ${H}" role="img" aria-label="All AI jobs over the whole history, with the chosen range boxed">${g}</svg>`;
    // spec: null = no double-tap reset here; the strip is for picking, RESET sits above it.
    wireBrush(el.querySelector("svg"), { W, L, R, dom, spec: null }, (s, e) => setRange(s, e), null);
  }

  function table(B) {
    const byTitle = Object.fromEntries(K.trendState.filter(s => s.spec.kind !== "snap").map(s => [s.spec.title, s]));
    const cols = [["PRs opened", TRENDS[0], 0], ["PRs merged", TRENDS[0], 1], ["Tickets opened", TRENDS[1], 0], ["Tickets done", TRENDS[1], 1],
      ["AI jobs", TRENDS[2], -1], ["Cost", TRENDS[3], -1], ["Failed", TRENDS[6], 0]];
    const cell = (spec, k, i) => {
      const st = byTitle[spec.title]; if (!st) return "";
      const vs = k < 0 ? st.data.map(s => s.pts[i].v) : [st.data[k].pts[i].v];
      if (vs.every(v => v === null)) return "–";
      const v = vs.reduce((a, b) => a + (b || 0), 0);
      return spec.money ? money(v) : v;
    };
    let rows = "";
    for (let i = B.n - 1; i >= 0; i--) {
      const a = B.b0 + i * B.size;
      rows += `<tr><td>${esc(B.size >= DAY ? dayName(wall(a)) : when2(a))}</td>${cols.map(c => `<td>${esc(cell(c[1], c[2], i))}</td>`).join("")}</tr>`;
    }
    $("hr-tablewrap").innerHTML = `<table><thead><tr><th>From (Melbourne)</th>${cols.map(c => `<th>${c[0]}</th>`).join("")}</tr></thead><tbody>${rows}</tbody></table>`;
  }

  Object.assign(K, { wireBrush, hoverAll, tip, drawOverview, table });
})();
