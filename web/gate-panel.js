/* The voice gate panel (#898): the last voices ARVEX ignored, so Dilshan can tune ARVEX_VOICE_MATCH_THRESHOLD.
   Hidden until the backend's `panel` message (name "gate") opens it; it then follows the `voices_ignored` event
   ({items:[{at, score, media}], threshold, media_threshold}, newest first). The event is dropped while the panel is shut.
   It never takes the keyboard, so Space still talks while tuning. Look numbers are the --gate-* tokens in gate-panel.css.
   Everything goes in with textContent, never innerHTML, and a closed panel holds no rows. */
(function () {
  "use strict";

  const MAX_ROWS = 5;                 // the gate keeps 5 (KEPT in arvex/speakergate.py)
  const GATE_AUTOCLOSE_MS = 60_000;   // like the memory page; restarts on every update
  const NEW_HOLD_MS = 2500;           // keep in step with --gate-new-hold in gate-panel.css
  const CLEAR_MS = 260;               // after the fade (--gate-out is 220 ms, 200 ms with reduced motion), empty the rows

  const pad = (n) => String(n).padStart(2, "0");
  const finite = (v) => typeof v === "number" && Number.isFinite(v);
  const clamp01 = (v) => Math.min(1, Math.max(0, v));

  /** Local wall-clock time of a unix-seconds stamp, as HH:MM:SS. */
  function clock(at) {
    const d = new Date(at * 1000);
    return `${pad(d.getHours())}:${pad(d.getMinutes())}:${pad(d.getSeconds())}`;
  }

  /** The rows worth showing, or null for a message that isn't a list. Bad items are dropped. */
  function clean(msg) {
    if (!msg || !Array.isArray(msg.items)) return null;
    const items = msg.items
      .filter((it) => it && finite(it.at) && finite(it.score))
      .slice(0, MAX_ROWS)
      .map((it) => ({ at: it.at, score: it.score, media: it.media === true }));
    const threshold = finite(msg.threshold) ? msg.threshold : null;
    const mediaThreshold = finite(msg.media_threshold) ? msg.media_threshold : null;
    return { items, threshold, mediaThreshold };
  }

  /** `onClose()` is called when the panel closes on the face itself (button, Esc, timer), so the backend can be told. */
  function create({ doc, onClose }) {
    const make = (tag, cls, text) => {
      const el = doc.createElement(tag);
      if (cls) el.className = cls;
      if (text) el.textContent = text;
      return el;
    };

    const panel = make("section", "gate-panel");
    panel.setAttribute("role", "region");
    panel.setAttribute("aria-labelledby", "gate-title");
    const head = make("header", "memory-head");
    const title = make("h2", "", "Ignored voices");
    title.id = "gate-title";
    const close = make("button", "memory-btn", "Close");
    close.type = "button";
    close.addEventListener("click", () => hide(true));
    head.append(title, close);
    const limits = make("p", "gate-limits");
    limits.hidden = true;
    const empty = make("p", "memory-empty", "No voices ignored yet.");
    empty.hidden = true;  // until the list arrives, so an open panel doesn't flash it before the rows
    const list = make("ol", "gate-list");
    const note = make("p", "memory-note", "Say “close that” or press I.");
    panel.append(head, limits, empty, list, note);
    doc.body.append(panel);

    let open = false;
    let topAt = null;     // `at` of the top row on screen, to spot a new one; null before the first list
    let closeTimer = 0;
    let clearTimer = 0;
    let newTimer = 0;

    function armAutoClose() {
      clearTimeout(closeTimer);
      closeTimer = setTimeout(() => hide(true), GATE_AUTOCLOSE_MS);
    }

    function clearRows() {
      list.replaceChildren();
      limits.textContent = "";
      limits.hidden = true;
      empty.hidden = true;
    }

    function row(it, threshold, mediaThreshold) {
      const item = make("li", "gate-row");
      const bar = make("span", "gate-bar");
      const fill = make("span", "gate-fill");
      fill.style.setProperty("--score", clamp01(it.score).toFixed(3));
      bar.append(fill);
      const line = it.media ? mediaThreshold : threshold;
      if (line !== null) {
        const tick = make("span", "gate-tick");
        tick.style.left = `${(clamp01(line) * 100).toFixed(1)}%`;
        bar.append(tick);
      }
      const tag = make("span", it.media ? "gate-media" : "gate-media off", it.media ? "media" : "");  // keeps the bars lined up
      item.append(make("span", "gate-time", clock(it.at)), make("span", "gate-score", it.score.toFixed(2)), tag, bar);
      return item;
    }

    function show() {
      clearTimeout(clearTimer);
      if (!open) {
        open = true;
        topAt = null;
        clearRows();
        panel.classList.add("on");
      }
      armAutoClose();
    }

    /** Fade out, then remove the rows. `byHand`: closed on the face, so tell the backend. */
    function hide(byHand) {
      clearTimeout(closeTimer);
      clearTimeout(newTimer);
      if (!open) return;
      open = false;
      topAt = null;
      panel.classList.remove("on");
      clearTimeout(clearTimer);
      clearTimer = setTimeout(clearRows, CLEAR_MS);
      if (byHand && onClose) onClose();
    }

    /** A `voices_ignored` event: replace the list in place. Ignored while the panel is shut. */
    function update(msg) {
      if (!open) return;
      const next = clean(msg);
      if (!next) return;
      const { items, threshold, mediaThreshold } = next;
      const rows = items.map((it) => row(it, threshold, mediaThreshold));
      const fresh = topAt !== null && items.length > 0 && items[0].at !== topAt;
      topAt = items.length ? items[0].at : 0;
      clearTimeout(newTimer);
      if (fresh) {
        rows[0].classList.add("new");
        const top = rows[0];
        newTimer = setTimeout(() => top.classList.remove("new"), NEW_HOLD_MS);
      }
      list.replaceChildren(...rows);
      empty.hidden = items.length > 0;
      if (threshold !== null && mediaThreshold !== null) {
        limits.textContent = `${threshold.toFixed(2)} · media ${mediaThreshold.toFixed(2)}`;
        limits.hidden = false;
      } else {
        limits.textContent = "";
        limits.hidden = true;
      }
      armAutoClose();
    }

    return { show, hide, update, isOpen: () => open };
  }

  window.ArvexGatePanel = { create, clock };
})();
