/* Timers, alarms and the stopwatch for app.js (#92, #708; moved out of app.js, #1780). */
(function () {
"use strict";

function create({ $ }) {
  // ---- timers and alarms (#92) ----------------------------------------------
  // One dock on the left, the same on every face design. The backend sends the list only when it
  // changes; each ring is drawn from `ends_at` (epoch seconds), once a second.
  const TIMER = { shown: 3, soon: 60, alarmRingFrom: 600, doneBreaths: 3, breath: 700, fadeMs: 400 };
  // A stopwatch (#708) counts up from `started_at`: a full ring with a dot going round once a minute.
  const STOPWATCH = { sweepS: 60, holdMs: 2500, fadeMs: 400, smallFontFrom: 3600 };
  const SVG_NS = "http://www.w3.org/2000/svg";
  const RING_R = 44;
  const RING_LEN = 2 * Math.PI * RING_R;
  const timerDock = $("timers");
  const reducedMotion = window.matchMedia("(prefers-reduced-motion: reduce)");
  const timerEls = new Map();  // id -> { root, item, ... }
  let timerItems = [];
  let timerTick = null;

  function svgEl(name, attrs) {
    const el = document.createElementNS(SVG_NS, name);
    for (const [k, v] of Object.entries(attrs)) el.setAttribute(k, v);
    return el;
  }

  function clockText(secs) {
    if (secs >= 3600) return `${Math.floor(secs / 3600)}h${String(Math.floor((secs % 3600) / 60)).padStart(2, "0")}`;
    if (secs >= 600) return `${Math.ceil(secs / 60)}m`;
    return `${Math.floor(secs / 60)}:${String(secs % 60).padStart(2, "0")}`;
  }

  function stopwatchText(secs) {  // "04:12", then "1:04:12" from an hour
    const two = (n) => String(n).padStart(2, "0");
    const mmss = `${two(Math.floor((secs % 3600) / 60))}:${two(secs % 60)}`;
    return secs >= 3600 ? `${Math.floor(secs / 3600)}:${mmss}` : mmss;
  }

  function minutesText(secs) {
    return secs < 60 ? "<1 MIN" : `${Math.ceil(secs / 60)} MIN`;
  }

  function alarmClock(item) {
    const d = new Date(item.ends_at * 1000);
    return `${String(d.getHours()).padStart(2, "0")}:${String(d.getMinutes()).padStart(2, "0")}`;
  }

  function buildTimer(item) {
    const root = document.createElement("div");
    root.className = `timer ${item.kind}`;
    const entry = { root, item, ring: null, arc: null, glow: null, num: null, chip: null, mode: "" };
    const label = document.createElement("div");
    label.className = "timer-label";
    label.textContent = (item.label || item.kind).toUpperCase();  // textContent: the label is data
    root.append(entry.holder = document.createElement("div"), label);
    return entry;
  }

  function buildRing(entry) {
    const svg = svgEl("svg", { viewBox: "0 0 100 100", class: "timer-ring", "aria-hidden": "true" });
    svg.append(svgEl("circle", { cx: 50, cy: 50, r: RING_R, class: "timer-track" }));
    entry.glow = svgEl("circle", { cx: 50, cy: 50, r: RING_R, class: "timer-glow", transform: "rotate(-90 50 50)" });
    entry.arc = svgEl("circle", { cx: 50, cy: 50, r: RING_R, class: "timer-arc", transform: "rotate(-90 50 50)" });
    for (const arc of [entry.glow, entry.arc]) arc.setAttribute("stroke-dasharray", RING_LEN.toFixed(2));
    svg.append(entry.glow, entry.arc);
    entry.num = document.createElement("span");
    entry.num.className = "timer-num";
    entry.holder.className = "timer-disc";
    entry.holder.replaceChildren(svg, entry.num);
  }

  function buildStopwatch(entry, nowS) {
    const svg = svgEl("svg", { viewBox: "0 0 100 100", class: "timer-ring", "aria-hidden": "true" });
    svg.append(svgEl("circle", { cx: 50, cy: 50, r: RING_R, class: "stopwatch-track" }));
    const sweep = svgEl("g", { class: "stopwatch-sweep" });
    sweep.append(svgEl("circle", { cx: 50, cy: 50 - RING_R, class: "stopwatch-dot" }));
    // A negative delay puts the dot where it would be now, so it stays in step after a reconnect.
    sweep.style.animationDelay = `-${(Math.max(0, nowS - entry.item.started_at) % STOPWATCH.sweepS).toFixed(2)}s`;
    svg.append(sweep);
    entry.num = document.createElement("span");
    entry.num.className = "timer-num";
    entry.holder.className = "timer-disc";
    entry.holder.replaceChildren(svg, entry.num);
  }

  function paintStopwatch(entry, nowS) {
    if (entry.mode !== "stopwatch") {
      buildStopwatch(entry, nowS);
      entry.mode = "stopwatch";
    }
    const secs = Math.max(0, Math.floor(nowS - entry.item.started_at));
    entry.num.textContent = stopwatchText(secs);
    entry.num.classList.toggle("long", secs >= STOPWATCH.smallFontFrom);
  }

  function paintTimer(entry, nowS) {
    const { item } = entry;
    if (item.kind === "stopwatch") {  // counts up: no arc, no "soon", the same with reduced motion
      paintStopwatch(entry, nowS);
      return;
    }
    const left = Math.max(0, Math.ceil(item.ends_at - nowS));
    const asChip = item.kind === "alarm" && left > TIMER.alarmRingFrom;
    if (reducedMotion.matches || asChip) {
      const mode = asChip ? "text-chip" : "text-disc";
      if (entry.mode !== mode) {
        entry.holder.className = asChip ? "timer-chip" : "timer-disc";
        entry.num = document.createElement("span");
        entry.num.className = "timer-num";
        entry.holder.replaceChildren(entry.num);
        entry.mode = mode;
      }
      entry.num.textContent = asChip ? `ALARM ${alarmClock(item)}` : minutesText(left);
      return;
    }
    if (entry.mode !== "ring") {
      buildRing(entry);
      entry.mode = "ring";
    }
    const frac = Math.min(1, Math.max(0, (item.ends_at - nowS) / item.total_s));
    const offset = (RING_LEN * (1 - frac)).toFixed(2);
    entry.arc.setAttribute("stroke-dashoffset", offset);
    entry.glow.setAttribute("stroke-dashoffset", offset);
    entry.num.textContent = clockText(left);
    entry.root.classList.toggle("soon", left <= TIMER.soon);
  }

  function paintTimers() {
    const nowS = Date.now() / 1000;
    for (const entry of timerEls.values()) if (!entry.leaving) paintTimer(entry, nowS);
  }

  function leaveTimer(id, how) {  // how: "done" (it rang), "gone" (cancelled) or "stopped" (a stopwatch)
    const entry = timerEls.get(id);
    if (!entry || entry.leaving) return;
    entry.leaving = true;  // paintTimers skips it, so a stopped stopwatch keeps its final time
    entry.root.classList.add(how);
    let ms = 300;
    if (how === "stopped") ms = STOPWATCH.holdMs + (reducedMotion.matches ? 200 : STOPWATCH.fadeMs);
    else if (how === "done" && !reducedMotion.matches) ms = TIMER.doneBreaths * TIMER.breath + TIMER.fadeMs;
    setTimeout(() => { entry.root.remove(); timerEls.delete(id); showMore(); }, ms);
  }

  function showMore() {
    const live = timerItems;
    let more = timerDock.querySelector(".timer-more");
    if (live.length <= TIMER.shown) { if (more) more.remove(); }
    else {
      if (!more) { more = document.createElement("div"); more.className = "timer-more"; timerDock.append(more); }
      more.textContent = `+${live.length - TIMER.shown} MORE`;
    }
    timerDock.hidden = timerEls.size === 0 && live.length === 0;
  }

  function setTimers(items) {
    const nowS = Date.now() / 1000;
    const soonest = (i) => (i.kind === "stopwatch" ? -Infinity : i.ends_at);  // a stopwatch always first
    const next = items.slice().sort((a, b) => soonest(a) - soonest(b));
    const ids = new Set(next.map((i) => i.id));
    for (const old of timerItems) {
      if (ids.has(old.id)) continue;
      if (old.kind === "stopwatch") leaveTimer(old.id, "stopped");
      else leaveTimer(old.id, nowS >= old.ends_at - 1.5 ? "done" : "gone");
    }
    timerItems = next;
    next.slice(0, TIMER.shown).forEach((item, index) => {
      let entry = timerEls.get(item.id);
      if (!entry) {
        entry = buildTimer(item);
        timerEls.set(item.id, entry);
      }
      entry.item = item;
      timerDock.insertBefore(entry.root, timerDock.children[index] || null);
    });
    for (const [id, entry] of timerEls) {  // past the first three: hidden behind "+N MORE"
      if (!entry.leaving && !next.slice(0, TIMER.shown).some((i) => i.id === id)) {
        entry.root.remove();
        timerEls.delete(id);
      }
    }
    paintTimers();
    showMore();
    if (next.length && timerTick === null) timerTick = setInterval(paintTimers, 1000);
    if (!next.length && timerTick !== null) { clearInterval(timerTick); timerTick = null; }
  }

  document.addEventListener("visibilitychange", () => { if (!document.hidden) paintTimers(); });

  return { set: setTimers, items: () => timerItems };
}

(window.ArvexApp = window.ArvexApp || {}).timers = { create };
})();
