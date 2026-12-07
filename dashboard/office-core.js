"use strict";
const STAGES = [
  ["Working now", "var(--good)", "An AI worker is on it right now"],
  ["In review", "var(--s1)", "Code is written; reviewers are checking it"],
  ["In progress", "var(--s3)", "Started, between steps"],
  ["Failed", "var(--crit)", "The last try failed; the office will retry"],
  ["Blocked", "var(--serious)", "Waiting on an answer or another ticket"],
  ["Waiting", "var(--axis)", "In the queue, not started yet"],
];
const STAGE_COLOR = Object.fromEntries(STAGES.map(s => [s[0], s[1]]));
const SLOW_KIND = { paused: "Paused", usage: "Usage limit", queue: "Test queue", "slow-run": "Slow run", review: "Waiting for review", conflict: "Merge conflict", blocked: "Blocked", failed: "Failed run" };
const PR_STATES = [
  ["Approved, merging", "var(--good)"], ["Waiting for review", "var(--s1)"], ["Fixing review comments", "var(--s4)"],
  ["Merge conflict", "var(--crit)"], ["Draft", "var(--axis)"],
];
const GROUP_COLOR = { Building: "var(--s1)", Checking: "var(--s2)", Planning: "var(--s3)" };
const reloadAt = Date.now() + 10 * 60 * 1000;
let DATA = null, liveRuns = null, filter = "All", shown = 40, repo = "", web = "https://github.com";

const $ = id => document.getElementById(id);
const num = n => Number(n) || 0;
// Links only ever go to GitHub; anything else in the data becomes a dead link.
const link = u => /^https:\/\/github\.com\/[\w./#?=&-]*$/.test(u || "") || (web !== "https://github.com" && (u || "").startsWith(web + "/") && /^[\w./#?=&:-]*$/.test(u)) ? u : "#";
const esc = s => String(s ?? "").replace(/[&<>"']/g, c => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" })[c]);
const money = v => "$" + (v >= 100 ? Math.round(v).toLocaleString() : (+v).toFixed(2));
const melTime = d => d.toLocaleString("en-AU", { timeZone: "Australia/Melbourne", weekday: "short", day: "numeric", month: "short", hour: "numeric", minute: "2-digit" });
const ago = iso => { const m = Math.round((Date.now() - new Date(iso)) / 60000); return m < 1 ? "just now" : m < 60 ? `${m} min ago` : `${Math.floor(m / 60)} h ${m % 60} min ago`; };
const mins = m => m < 60 ? `${m} min` : `${Math.floor(m / 60)} h ${m % 60} min`;
const initials = s => s.split(/\s+/).filter(Boolean).slice(0, 2).map(w => w[0].toUpperCase()).join("");

// Tooltip shared by every chart: hover on desktop, tap on phone.
const tip = $("tip");
function showTip(e, text) { tip.textContent = text; tip.style.opacity = 1; const x = Math.min(e.clientX + 12, innerWidth - tip.offsetWidth - 8); tip.style.left = x + "px"; tip.style.top = (e.clientY - tip.offsetHeight - 12) + "px"; }
function hideTip() { tip.style.opacity = 0; }
document.addEventListener("pointerdown", e => { if (!e.target.closest("[data-tip]")) hideTip(); });
function wireTips(root) {
  root.querySelectorAll("[data-tip]").forEach(el => {
    el.addEventListener("pointermove", e => showTip(e, el.dataset.tip));
    el.addEventListener("pointerdown", e => showTip(e, el.dataset.tip));
    el.addEventListener("pointerleave", hideTip);
  });
}

// A vertical bar chart (one or two series side by side, or stacked) as inline SVG.
function bars(el, rows, series, { stacked = false, fmt = v => v, label = r => r.label, every = 1, min = 1 } = {}) {
  const W = Math.max(280, el.clientWidth || 640), H = 180, L = 40, B = 22, T = 8;
  const totals = rows.map(r => stacked ? series.reduce((a, s) => a + (r[s.key] || 0), 0) : Math.max(...series.map(s => r[s.key] || 0)));
  let max = Math.max(min, ...totals);
  const step = niceStep(max); max = Math.ceil(max / step) * step || 1;
  const pw = (W - L) / rows.length, y = v => T + (H - T - B) * (1 - v / max);
  let g = "";
  for (let v = 0; v <= max + 1e-9; v += step) g += `<line class="gridline" x1="${L}" x2="${W}" y1="${y(v)}" y2="${y(v)}"/><text x="${L - 6}" y="${y(v) + 4}" text-anchor="end">${fmt(v)}</text>`;
  rows.forEach((r, i) => {
    const x0 = L + i * pw;
    const tipText = `${label(r)}\n` + series.map(s => `${s.name}: ${fmt(r[s.key] || 0)}`).join("\n");
    if (stacked) {
      let acc = 0; const bw = Math.max(2, pw * 0.7);
      series.forEach(s => { const v = r[s.key] || 0; if (!v) return; const y1 = y(acc + v), y0 = y(acc); g += `<rect x="${x0 + (pw - bw) / 2}" y="${y1}" width="${bw}" height="${Math.max(0, y0 - y1 - (acc ? 1 : 0))}" fill="${s.color}" rx="2"/>`; acc += v; });
    } else {
      const bw = Math.max(2, pw * 0.72 / series.length);
      series.forEach((s, k) => { const v = r[s.key] || 0; const x = x0 + (pw - bw * series.length) / 2 + k * bw; g += `<rect x="${x + 1}" y="${y(v)}" width="${bw - 2}" height="${y(0) - y(v)}" fill="${s.color}" rx="3"/>`; });
    }
    g += `<rect x="${x0}" y="${T}" width="${pw}" height="${H - T - B}" fill="transparent" data-tip="${esc(tipText)}"/>`;
    if (i % every === 0) g += `<text x="${x0 + pw / 2}" y="${H - 6}" text-anchor="middle">${esc(label(r))}</text>`;
  });
  g += `<line class="base" x1="${L}" x2="${W}" y1="${y(0)}" y2="${y(0)}"/>`;
  el.innerHTML = `<svg class="chart" viewBox="0 0 ${W} ${H}" role="img" aria-label="bar chart">${g}</svg>`;
  wireTips(el);
}
function niceStep(max) { const raw = max / 4, p = Math.pow(10, Math.floor(Math.log10(raw))), n = raw / p; return (n <= 1 ? 1 : n <= 2 ? 2 : n <= 5 ? 5 : 10) * p; }

// Horizontal bars with a label and value on each row.
function hbars(el, rows, { color = "var(--s1)", fmt = v => v, max } = {}) {
  max = max || Math.max(1e-9, ...rows.map(r => r.value));
  el.innerHTML = rows.map(r => `<div class="bar-row" data-tip="${esc(`${r.label}\n${fmt(r.value)}`)}"><span class="lbl">${esc(r.label)}</span><div class="track"><div class="fill" style="width:${Math.max(r.value ? 1.5 : 0, 100 * r.value / max)}%;background:${r.color || color}"></div></div><span class="val">${fmt(r.value)}</span></div>`).join("") || `<p class="empty">Nothing yet.</p>`;
  wireTips(el);
}

// A 100% stacked strip with a legend that names every part and its count.
function strip(barEl, legendEl, parts) {
  const total = parts.reduce((a, p) => a + p.value, 0) || 1;
  barEl.innerHTML = parts.filter(p => p.value).map(p => `<div style="flex:${num(p.value)};background:${p.color}" data-tip="${esc(`${p.label}: ${num(p.value)}${p.note ? "\n" + p.note : ""}`)}"></div>`).join("");
  legendEl.innerHTML = parts.map(p => `<span><i style="background:${p.color}"></i>${esc(p.label)} <b>${num(p.value)}</b></span>`).join("");
  barEl.setAttribute("aria-label", parts.map(p => `${p.label} ${p.value}`).join(", "));
  wireTips(barEl);
}
