/* The "Taking notes" sign, shared by the face (app.js) and the side screens (screen.js).
   It follows only the backend's `notes` data ({active, paused, started_at, elapsed_s}), never the face state,
   so it stays up while ARVEX listens, thinks, speaks or sleeps. started_at is epoch seconds, already moved
   later by any time spent paused, so a running timer is now - started_at and a paused one is elapsed_s. */
(function () {
  "use strict";

  const LABEL_ON = "Taking notes";
  const LABEL_PAUSED = "Notes paused";
  const TICK_MS = 250;  // the timer shows whole seconds; a quarter second keeps it from lagging

  /** mm:ss, or h:mm:ss from one hour. */
  function formatElapsed(seconds) {
    const total = Math.max(0, Math.floor(Number(seconds) || 0));
    const h = Math.floor(total / 3600);
    const m = Math.floor((total % 3600) / 60);
    const s = total % 60;
    const two = (n) => String(n).padStart(2, "0");
    return h > 0 ? `${h}:${two(m)}:${two(s)}` : `${two(m)}:${two(s)}`;
  }

  /** Seconds on the timer for `info` at `nowMs` (epoch milliseconds). */
  function elapsedFor(info, nowMs) {
    if (info.paused) return Number(info.elapsed_s) || 0;
    const started = Number(info.started_at);
    return started > 0 ? nowMs / 1000 - started : Number(info.elapsed_s) || 0;
  }

  function create(root) {
    const label = root.querySelector(".notes-label");
    const time = root.querySelector(".notes-time");
    let info = null;
    let timer = 0;

    function paint() {
      if (!info) return;
      time.textContent = formatElapsed(elapsedFor(info, Date.now()));
    }

    function set(next) {
      const on = !!(next && next.active);
      info = on ? next : null;
      root.classList.toggle("on", on);
      root.classList.toggle("paused", on && !!next.paused);
      if (on) label.textContent = next.paused ? LABEL_PAUSED : LABEL_ON;
      clearInterval(timer);
      timer = 0;
      if (!on) return;  // the old text stays while the sign fades out
      paint();
      if (!next.paused) timer = setInterval(paint, TICK_MS);
    }

    return { set };
  }

  window.ArvexNotesSign = { create, formatElapsed, elapsedFor };
})();
