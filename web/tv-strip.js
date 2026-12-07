/* The TV's job strip (#84): the bottom-right block on the TV with the "Last alert" line (web/alert-card.js), the
   "2 jobs running" header and up to 3 job rows (● running, ✓ finished, ✕ failed, – cancelled or timed out). It
   follows the backend's `job` messages (arvex/tvboard_jobs.py) on the main face, and /health → tv on a side screen.
   A finished row drops off 20 s later. The PC strip (web/confirm-strip.js) is unchanged; the CSS shows this block
   only at TV size. Text goes in with textContent only. */
(function () {
  "use strict";

  const MAX_ROWS = 3;          // MAX_JOB_ROWS in arvex/tvboard_text.py
  const MAX_KEPT = 20;         // MAX_JOBS_KEPT there: finished rows kept at most
  const ROW_HOLD_MS = 20000;   // HOLD_SECONDS there
  const MARK = { running: "●", finished: "✓", failed: "✕" };  // anything else (cancelled, timed out) is "–"

  /** `lastLine` is the alert cards' "Last alert" line, shown at the top of this block. */
  function create({ doc, lastLine }) {
    const make = (tag, cls, text) => {
      const el = doc.createElement(tag);
      if (cls) el.className = cls;
      if (text) el.textContent = text;
      return el;
    };
    const block = make("div", "tv-strip");
    block.setAttribute("role", "status");
    const head = make("div", "tvjob-head");
    const list = make("ul", "tvjob-rows");
    if (lastLine) block.append(lastLine);
    block.append(head, list);
    doc.body.append(block);

    const rows = new Map();  // id -> {id, title, status, timer}; in the order they started, like the server's
    let running = 0;

    function paint() {
      const all = [...rows.values()];
      const shown = [...all.filter((r) => r.status === "running").reverse(),
                     ...all.filter((r) => r.status !== "running").reverse()].slice(0, MAX_ROWS);
      head.textContent = running > 0 ? `${running} ${running === 1 ? "job" : "jobs"} running` : "";
      list.replaceChildren(...shown.map((r) => {
        const li = make("li", "tvjob");
        li.dataset.status = Object.prototype.hasOwnProperty.call(MARK, r.status) ? r.status : "stopped";
        li.append(make("span", "tvjob-mark", MARK[li.dataset.status] || "–"), make("span", "tvjob-title", r.title));
        return li;
      }));
      block.classList.toggle("jobs", running > 0 || shown.length > 0);  // with neither, only "Last alert" stays
    }

    function forget(id) {
      const row = rows.get(id);
      if (row) clearTimeout(row.timer);
      rows.delete(id);
    }

    function put(id, title, status, holdMs) {
      const old = rows.get(id);
      if (old) clearTimeout(old.timer);
      const row = { id, title, status, timer: 0 };
      if (status !== "running") row.timer = setTimeout(() => { forget(id); paint(); }, Math.max(0, holdMs));
      rows.set(id, row);  // an update keeps its place, as a dict update does on the server
      const done = [...rows.values()].filter((r) => r.status !== "running");
      for (const r of done.slice(0, Math.max(0, rows.size - MAX_KEPT))) forget(r.id);
    }

    const ok = (j) => j && typeof j.id === "string" && j.id && typeof j.title === "string" && typeof j.status === "string";

    /** The main face's `job` message: {id, title, status, running}. */
    function onJob(msg) {
      if (!ok(msg)) return;
      put(msg.id, msg.title, msg.status, ROW_HOLD_MS);
      const n = Number(msg.running);
      running = Number.isInteger(n) && n > 0 ? n : 0;
      paint();
    }

    /** A side screen's copy: tv.jobs (each with `until`, epoch seconds, or null while running) and tv.running. */
    function apply(jobs, count) {
      const wanted = (Array.isArray(jobs) ? jobs : []).filter(ok);
      for (const id of [...rows.keys()]) forget(id);
      for (const j of wanted.slice().reverse()) {  // the server sends them newest first
        put(j.id, j.title, j.status, Number.isFinite(j.until) ? j.until * 1000 - Date.now() : ROW_HOLD_MS);
      }
      const n = Number(count);
      running = Number.isInteger(n) && n > 0 ? n : 0;
      paint();
    }

    /** The link dropped, or this side screen isn't the TV any more. */
    function reset() {
      for (const id of [...rows.keys()]) forget(id);
      running = 0;
      paint();
    }

    paint();
    return { el: block, onJob, apply, reset };
  }

  window.ArvexTvStrip = { create, MAX_ROWS };
})();
