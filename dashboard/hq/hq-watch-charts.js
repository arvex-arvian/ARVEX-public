// The bug watch dashboard, part 3 of 4 (#1712): drawing the charts on their canvases. Loads after hq-watch-base.js.
"use strict";
(function () {
  const { COL, STATE, LAST_TURNS, num, rows, avg, hourName, label, read } = globalThis.BugWatchParts;

  // ---- Charts ----
  function surface(canvas) {
    const dpr = globalThis.devicePixelRatio || 1, w = canvas.clientWidth, h = canvas.clientHeight;
    canvas.width = Math.round(w * dpr); canvas.height = Math.round(h * dpr);
    const g = canvas.getContext("2d");
    g.setTransform(dpr, 0, 0, dpr, 0, 0); g.clearRect(0, 0, w, h);
    return { g, w, h };
  }
  const say = (g, w, h, big, small) => {
    g.fillStyle = COL.text; g.font = "600 13px system-ui"; g.textAlign = "center"; g.fillText(big, w / 2, h / 2 - 4);
    if (small) { g.fillStyle = COL.muted; g.font = "12px system-ui"; g.fillText(small, w / 2, h / 2 + 14); }
    g.textAlign = "left";
  };

  // One monitor chart. spec: {win, max, max2, states, series:[{pts:[[t,v]], color, kind:'line'|'step', axis2}], lines:[[v,color,label]], quiet}
  function draw(canvas, spec, now) {
    const { g, w, h } = surface(canvas), pad = 14, H = h - pad - 4, X = t => w - (now - t) / spec.win * w;
    (spec.states || []).forEach((s, i, st) => {  // background band: what ARVEX was doing at each moment
      const x0 = Math.max(X(num(s[0])), 0), x1 = i + 1 < st.length ? X(num(st[i + 1][0])) : w, col = (STATE[s[1]] || [COL.muted])[0];
      if (x1 < 0) return;
      g.fillStyle = col; g.globalAlpha = 0.13; g.fillRect(x0, 0, x1 - x0, h);
      g.globalAlpha = 0.9; g.fillRect(x0, h - 4, x1 - x0, 4); g.globalAlpha = 1;
      if (x1 - x0 > 50) { g.font = "10px system-ui"; g.fillText(String(s[1]), x0 + 4, h - 8); }
    });
    const Y = (v, m) => pad + H - Math.min(num(v) / m, 1.05) * H;
    g.strokeStyle = "rgba(255,255,255,.07)"; g.lineWidth = 1;
    for (let i = 1; i < 10; i++) { const x = w * i / 10; g.beginPath(); g.moveTo(x, 0); g.lineTo(x, h); g.stroke(); }
    for (let i = 1; i < 4; i++) { const y = pad + H * i / 4; g.beginPath(); g.moveTo(0, y); g.lineTo(w, y); g.stroke(); }
    g.font = "10px system-ui"; g.fillStyle = COL.muted;
    g.fillText(spec.max + (spec.unit || ""), 4, pad - 3);
    if (spec.max2) { g.textAlign = "right"; g.fillText(spec.max2 + (spec.unit2 || ""), w - 4, pad - 3); g.textAlign = "left"; }
    (spec.lines || []).forEach(([v, col, lab]) => {
      const y = Y(v, spec.max); g.strokeStyle = col; g.setLineDash([4, 4]); g.beginPath(); g.moveTo(0, y); g.lineTo(w, y); g.stroke(); g.setLineDash([]);
      if (lab) { g.fillStyle = col; g.textAlign = "right"; g.fillText(lab, w - 4, y - 3); g.textAlign = "left"; }
    });
    spec.series.forEach(s => {
      const m = s.axis2 ? spec.max2 : spec.max, pts = s.pts.filter(p => p[0] >= now - spec.win - 5);
      g.shadowColor = s.color; g.shadowBlur = 6; g.strokeStyle = s.color; g.fillStyle = s.color; g.lineWidth = 2;
      if (s.kind === "line" && pts.length) {
        g.beginPath();  // a gap in the readings stays a gap: the feed wasn't running, so nothing is known there
        pts.forEach((p, i) => (i && !(spec.gap && p[0] - pts[i - 1][0] > spec.gap) ? g.lineTo(X(p[0]), Y(p[1], m)) : g.moveTo(X(p[0]), Y(p[1], m)))); g.stroke();
        const lp = pts[pts.length - 1];  // the moving head of the trace, like a heart monitor
        g.beginPath(); g.arc(X(lp[0]), Y(lp[1], m), 3.5, 0, 7); g.fill();
      } else if (s.kind === "step" && pts.length) {  // hold each value until the next one
        g.beginPath();
        pts.forEach((p, i) => { const x = Math.max(X(p[0]), 0), y = Y(p[1], m); if (i) { g.lineTo(x, Y(pts[i - 1][1], m)); g.lineTo(x, y); } else g.moveTo(x, y); });
        g.stroke();
        pts.forEach(p => { g.beginPath(); g.arc(Math.min(X(p[0]), w - 4), Y(p[1], m), 3.5, 0, 7); g.fill(); });
      }
      g.shadowBlur = 0;
    });
    if (spec.quiet && !spec.series.some(s => s.pts.length)) { g.fillStyle = COL.veil; g.fillRect(0, 0, w, h); say(g, w, h, spec.quiet, "It updates as soon as there's a new one."); }
  }

  // Plain bar chart: list = [{label, parts:[v...], colors:[...], top?}], optional dashed line {v, color, label}.
  function bars(canvas, list, opt = {}) {
    const { g, w, h } = surface(canvas);
    if (!list.length) { say(g, w, h, opt.empty || "Nothing yet today."); return; }
    const padB = opt.horizontal ? 6 : 18, padT = 16, total = b => b.parts.reduce((a, v) => a + v, 0);
    const max = Math.max(opt.max || 0, ...list.map(total)) * 1.12 || 1;
    g.font = "11px system-ui";
    if (opt.horizontal) {
      const rowH = Math.min(30, (h - padT) / list.length), lw = Math.min(170, w * 0.42);
      list.forEach((b, i) => {
        const y = padT / 2 + i * rowH; let x = lw;
        g.fillStyle = COL.muted; g.textAlign = "right"; g.fillText(b.label, lw - 6, y + rowH / 2 + 4, lw - 8);
        b.parts.forEach((v, j) => { const bw = v / max * (w - lw - 90); g.fillStyle = b.colors[j]; g.fillRect(x, y + rowH * 0.2, bw, rowH * 0.6); x += bw; });
        g.fillStyle = COL.text; g.textAlign = "left"; g.fillText(b.top || "", x + 6, y + rowH / 2 + 4);
      });
      return;
    }
    const bw = w / list.length, H = h - padB - padT, Y = v => padT + H - v / max * H;
    let labelEnd = -1;
    list.forEach((b, i) => {
      let base = 0;
      const x = i * bw + bw * 0.15, ww = bw * 0.7, mid = x + ww / 2;
      b.parts.forEach((v, j) => { if (v <= 0) return; g.fillStyle = b.colors[j]; g.fillRect(x, Y(base + v), ww, Y(base) - Y(base + v)); base += v; });
      g.textAlign = "center";
      if (b.top && g.measureText(b.top).width <= bw + 2) { g.fillStyle = COL.text; g.fillText(b.top, mid, Y(base) - 4); }
      const lw = g.measureText(b.label).width;
      if (b.label && mid - lw / 2 > labelEnd && mid + lw / 2 < w) { g.fillStyle = COL.muted; g.fillText(b.label, mid, h - 5); labelEnd = mid + lw / 2 + 3; }
    });
    if (opt.line) {  // last, so the bars can't cover its label
      const y = Y(opt.line.v), lab = opt.line.label, tw = g.measureText(lab).width + 8;
      g.strokeStyle = opt.line.color; g.lineWidth = 1; g.setLineDash([4, 4]); g.beginPath(); g.moveTo(0, y); g.lineTo(w, y); g.stroke(); g.setLineDash([]);
      g.fillStyle = COL.veil; g.fillRect(w - tw, y - 14, tw, 13);
      g.fillStyle = opt.line.color; g.textAlign = "right"; g.fillText(lab, w - 4, y - 3);
    }
    g.textAlign = "left";
  }

  function paintCharts(el, F, nowMs) {
    const { h, m, sp, turns, heard, barge, voice, tok, vit, states, series, events, threshold } = read(F), now = nowMs / 1000;
    const empty = F ? "Nothing yet today." : "No feed", noVoice = F ? "No spoken answers today." : "No feed";
    const t0 = vit.length ? num(vit[0][0]) : now;
    draw(el("c-vitals"), { win: Math.max(300, now - t0), gap: 300, max: 100, states, unit: "%", max2: num(h.ram_total_gb) || 32, unit2: " GB", quiet: F ? "No readings yet" : "No feed",
      series: [{ pts: vit.map(x => [num(x[0]), x[1]]), color: COL.cyan, kind: "line" },
        { pts: vit.map(x => [num(x[0]), x[3]]), color: COL.violet, kind: "line" },
        { pts: vit.map(x => [num(x[0]), x[2]]), color: COL.green, kind: "line", axis2: true }] }, now);
    const start = series.length ? Math.min(num(series[0][0]), now - 3600) : now - 3600;
    draw(el("c-money"), { win: now - start, max: +(Math.max(0.05, num(sp.today)) * 1.2).toFixed(2), unit: " US$", quiet: F ? "No answers today" : "No feed",
      series: [{ pts: series.length ? series.map(x => [num(x[0]), x[1]]).concat([[now, sp.today]]) : [], color: COL.green, kind: "line" }] }, now);
    bars(el("c-turns"), turns.slice(-LAST_TURNS).map(t => ({ label: "", top: num(t[3]).toFixed(1) + "s", colors: [COL.grey, COL.violet, COL.cyan],
      parts: [num(t[1]), Math.max(num(t[2]) - num(t[1]), 0), Math.max(num(t[3]) - num(t[2]), 0)] })), { max: 10, empty: noVoice, line: { v: 8, color: COL.red, label: "too slow" } });
    bars(el("c-cache"), tok.slice(-LAST_TURNS).map(t => { const all = num(t[1]) + num(t[2]) + num(t[3]);
      return { label: "", top: all ? Math.round(num(t[1]) / all * 100) + "%" : "", colors: [COL.green, COL.amber, COL.red], parts: [num(t[1]), num(t[2]), num(t[3])] }; }), { empty });
    bars(el("c-conf"), heard.slice(-LAST_TURNS).map(x => ({ label: "", top: num(x[1]).toFixed(2), colors: [COL.amber], parts: [num(x[1])] })),
      { max: 1, empty, line: { v: threshold, color: COL.green, label: "asks below " + threshold.toFixed(2) } });
    const bg = barge.slice(-LAST_TURNS), step = k => bg.map((x, i) => [i, x[k]]);
    draw(el("c-barge"), { win: Math.max(bg.length - 1, 1), max: +(Math.max(0.05, ...bg.map(x => num(x[1]))) * 1.1).toFixed(2), quiet: F ? "No interruptions today" : "No feed",
      series: [{ pts: step(4), color: COL.muted, kind: "step" }, { pts: step(3), color: COL.red, kind: "step" },
        { pts: step(2), color: COL.green, kind: "step" }, { pts: step(1), color: COL.cyan, kind: "step" }] }, Math.max(bg.length - 1, 1));
    const vc = voice.slice(-LAST_TURNS), lvl = k => vc.map((x, i) => [i, num(x[k])]);
    draw(el("c-voice"), { win: Math.max(vc.length - 1, 1), max: 1, quiet: F ? "No spoken turns today" : "No feed",
      series: [{ pts: lvl(2), color: COL.cyan, kind: "line" }, { pts: lvl(3), color: COL.green, kind: "line" },
        { pts: lvl(4), color: COL.amber, kind: "line" }, { pts: lvl(5), color: COL.violet, kind: "line" }] }, Math.max(vc.length - 1, 1));

    // wait histogram, in seconds
    bars(el("d-hist"), [0, 1, 2, 3, 4, 5, 6, 8, 10].map((lo, i, a) => ({ lo, hi: i + 1 < a.length ? a[i + 1] : Infinity })).map(b => {
      const n = turns.filter(t => num(t[3]) >= b.lo && num(t[3]) < b.hi).length, col = b.lo >= 8 ? COL.red : b.lo >= 4 ? COL.amber : COL.green;
      return { label: b.hi === Infinity ? b.lo + "s+" : b.lo + "-" + b.hi + "s", parts: [n], colors: [col], top: n ? String(n) : "" };
    }), { empty: noVoice });
    const hours = {}, slot = t => { const k = new Date(num(t) * 1000).getHours(); return (hours[k] = hours[k] || { n: 0, ask: 0, wait: [] }); };
    turns.forEach(t => { const s = slot(t[0]); s.n++; s.wait.push(num(t[3])); });
    heard.forEach(x => { slot(x[0]).ask++; });
    const hk = Object.keys(hours).map(Number).sort((a, b) => a - b);
    bars(el("d-hour"), hk.map(k => ({ label: hourName(k), parts: [Math.max(hours[k].n - hours[k].ask, 0), hours[k].ask], colors: [COL.cyan, COL.amber],
      top: hours[k].n ? Math.round(hours[k].ask / hours[k].n * 100) + "%" : "" })), { empty: noVoice });
    bars(el("d-wait"), hk.filter(k => hours[k].wait.length).map(k => { const a = avg(hours[k].wait);
      return { label: hourName(k), parts: [a], colors: [a > 6 ? COL.red : a > 4 ? COL.amber : COL.green], top: a.toFixed(1) + "s" }; }),
    { max: 5, empty: noVoice, line: { v: 4, color: COL.green, label: "good is under 4 s" } });
    bars(el("d-cost"), rows(sp.by_kind).slice(0, 6).map(([k, n, c]) => ({ label: String(k).replace("claude-", ""), parts: [num(c)], colors: [COL.green], top: num(n) + " · US$" + num(c).toFixed(3) })),
      { horizontal: true, empty });
    // sureness in tenths up to where it stops asking (Dilshan can raise that to 0.8); the last bar takes the rest.
    // The edges are i / 10, not lo + 0.1: 0.2 + 0.1 is 0.30000000000000004, so a sureness of 0.30 sat in two bars
    const tenths = Math.min(10, Math.max(5, Math.ceil(threshold * 10)));
    bars(el("d-conf"), Array.from({ length: tenths }, (_, i) => ({ lo: i / 10, hi: i + 1 < tenths ? (i + 1) / 10 : Infinity })).map(b => {
      const n = heard.filter(x => num(x[1]) >= b.lo && num(x[1]) < b.hi).length;
      return { label: b.lo.toFixed(1) + (b.hi === Infinity ? "+" : "-" + b.hi.toFixed(1)), parts: [n], colors: [COL.amber], top: n ? String(n) : "" };
    }), { empty });
    const slots = [];
    for (let s = Math.floor((now - 4 * 3600) / 900) * 900; s <= now; s += 900) slots.push(s);
    bars(el("d-prob"), slots.map(s => {
      const evs = events.filter(e => num(e.at) >= s && num(e.at) < s + 900), d = new Date(s * 1000);
      // red is what the problem list shows in red (crash, error, no reply, face closed), and phone drops
      const bad = evs.filter(e => label(e.kind)[1] === COL.red || /Phone dis/.test(String(e.line))).length;
      return { label: d.getMinutes() === 0 ? hourName(d.getHours()) : "", parts: [bad, evs.length - bad], colors: [COL.red, COL.amber], top: evs.length ? String(evs.length) : "" };
    }), { empty });
  }

  Object.assign(globalThis.BugWatchParts, { paintCharts });
})();
