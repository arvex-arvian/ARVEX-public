/* The action strip (#49; moved out of confirm-card.js, #1780). It follows the backend's `action` and `job` messages
   with textContent only. web/confirm-card.js builds it under the card and hands it those messages. */
(function () {
  "use strict";

  const STRIP_HOLD_MS = { done: 1200, failed: 2000, denied: 2000 };

  function create({ make }) {
    // ---- the strip ----
    const strip = make("div", "action-strip");
    strip.setAttribute("role", "status");
    const dot = make("span", "strip-dot");
    const stripText = make("span", "strip-text");
    const stripJobs = make("span", "strip-jobs");
    strip.append(dot, stripText, stripJobs);

    // ---- strip state ----
    let action = null;  // {id, text, status}
    let jobs = 0;
    let stripTimer = 0;

    function paintStrip() {
      const jobsText = jobs > 0 ? `${jobs} ${jobs === 1 ? "job" : "jobs"} running` : "";
      const mark = action ? (action.status === "running" ? "" : action.status === "done" ? "✓ " : "✕ ") : "";
      stripText.textContent = action ? mark + action.text : "";
      stripJobs.textContent = jobsText ? (action ? " · " : "· ") + jobsText : "";
      strip.dataset.status = action ? action.status : "";
      strip.classList.toggle("on", !!action || jobs > 0);
    }

    function onAction(msg) {
      if (!msg || typeof msg.id !== "string" || typeof msg.text !== "string") return;
      const status = msg.status;
      if (status === "running") {
        clearTimeout(stripTimer);
        action = { id: msg.id, text: msg.text, status };
      } else if (Object.prototype.hasOwnProperty.call(STRIP_HOLD_MS, status)) {
        if (action && action.id !== msg.id && action.status === "running") return;  // another action is still running
        clearTimeout(stripTimer);
        action = { id: msg.id, text: msg.text, status };
        stripTimer = setTimeout(() => { action = null; paintStrip(); }, STRIP_HOLD_MS[status]);
      } else {
        return;
      }
      paintStrip();
    }

    function onJob(msg) {
      const n = Number(msg && msg.running);
      jobs = Number.isInteger(n) && n > 0 ? n : 0;
      paintStrip();
    }

    /** Clear it at once: the link dropped. */
    function reset() {
      clearTimeout(stripTimer);
      action = null;
      jobs = 0;
      paintStrip();
    }

    return { el: strip, onAction, onJob, reset };
  }

  window.ArvexActionStrip = { create };
})();
