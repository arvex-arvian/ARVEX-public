/* The voice enrolment screen (#255): "ARVEX, learn my voice" opens a step-by-step card over the face.
   It follows only the backend's `enrol` messages (words, step numbers and the verdict word: never audio or
   scores) and the existing `level` messages for the meter. The microphone is the backend's: this page records
   nothing. A dropped WAV goes to the local server with fetch (POST /api/voice/enrol).
   `reduce` and `describe` are plain functions so a test can run them in node without a browser. */
(function () {
  "use strict";

  // The plain parts live in web/enrol-model.js (loaded first); node, for the tests, gets them with require.
  const enrolModel = typeof window !== "undefined" && window.ArvexEnrolModel ? window.ArvexEnrolModel
    : require("./enrol-model.js");
  const { ENROL, reduce, describe, smooth, litSegments, refuseFile, dropUpload } = enrolModel;

  function create(deps) {
    const $ = deps.$;
    const root = $("enrol");
    const meter = $("enrol-meter");
    const dots = $("enrol-dots");
    const buttons = $("enrol-buttons");
    const reduced = window.matchMedia && window.matchMedia("(prefers-reduced-motion: reduce)").matches;
    let model = null;
    let state = "idle";
    let level = 0;
    let target = 0;
    let lastFrame = 0;
    let raf = 0;
    let closeTimer = 0;
    let sawSpeaking = false;
    let returnFocus = null;
    const segments = [];
    for (let i = 0; i < ENROL.segments; i++) {
      const seg = document.createElement("span");
      seg.className = "enrol-seg";
      meter.append(seg);
      segments.push(seg);
    }

    function paintMeter() {
      const lit = litSegments(level, ENROL.segments);
      segments.forEach((seg, i) => {
        seg.classList.toggle("on", i < lit);
        seg.classList.toggle("hot", i < lit && i >= ENROL.segments * 0.9);
      });
    }

    function frame(now) {
      raf = 0;
      if (!model) return;
      level = smooth(level, target, now - lastFrame, ENROL.attackMs, reduced ? 150 : ENROL.releaseMs);
      lastFrame = now;
      paintMeter();
      raf = requestAnimationFrame(frame);
    }

    function paint(instant) {
      const view = describe(model, state);
      const wasOpen = !root.hidden;
      if (!view) {
        root.hidden = true;
        document.body.classList.remove("enrolling");
        if (returnFocus && returnFocus.focus) returnFocus.focus();
        returnFocus = null;
        return;
      }
      if (!wasOpen) {
        returnFocus = document.activeElement;
        root.classList.toggle("instant", !!instant);
      }
      root.hidden = false;
      document.body.classList.add("enrolling");
      $("enrol-progress").textContent = view.progress;
      $("enrol-sentence").textContent = view.sentence;
      $("enrol-rec").hidden = !view.rec;
      meter.classList.toggle("live", view.meter);
      meter.hidden = !view.showMeter;
      const result = $("enrol-result");
      result.textContent = view.result;
      result.dataset.kind = view.kind;
      const bars = $("enrol-bars");
      bars.hidden = !view.bars;
      [...bars.children].forEach((bar, i) => bar.classList.toggle("on", i < view.bars));
      $("enrol-hint").textContent = view.hint;
      dots.replaceChildren();
      for (let i = 0; i < view.total; i++) {
        const dot = document.createElement("span");
        dot.className = "enrol-dot" + (i < view.dots ? " done" : i === view.dots ? " current" : "");
        dots.append(dot);
      }
      const had = buttons.querySelector("button:focus") ? document.activeElement.dataset.action : null;
      buttons.replaceChildren();
      for (const spec of view.buttons) {
        const button = document.createElement("button");
        button.type = "button";
        button.className = "memory-btn" + (spec.primary ? " primary" : "");
        button.textContent = spec.label;
        button.dataset.action = spec.action;
        button.disabled = !!spec.disabled;
        button.addEventListener("click", () => act(spec.action));
        buttons.append(button);
      }
      const keep = had && buttons.querySelector(`[data-action="${had}"]:not(:disabled)`);
      const first = keep || buttons.querySelector("button.primary:not(:disabled)") || buttons.querySelector("button");
      if (first && (!wasOpen || !buttons.contains(document.activeElement))) first.focus();
      if (!raf) { lastFrame = performance.now(); raf = requestAnimationFrame(frame); }
    }

    function close() {
      clearTimeout(closeTimer);
      model = null;
      level = target = 0;
      sawSpeaking = false;
      paint(false);
    }

    function act(action) {
      if (action === "close") {
        deps.send({ type: "enrol", action: "cancel" });  // harmless once it has finished
        close();
      } else {
        deps.send({ type: "enrol", action });
        if (action === "cancel" && model && (model.phase === "step" || model.phase === "test")) {
          // The backend sends `closed` itself; this just makes the click feel immediate if it is slow.
          closeTimer = setTimeout(close, 1500);
        }
      }
    }

    /** A backend `enrol` message (`instant`: the hello of a reloaded page, so no animation). */
    function apply(msg, instant) {
      clearTimeout(closeTimer);
      model = reduce(model, msg);
      if (msg.phase === "done") {
        sawSpeaking = state === "speaking";
        closeTimer = setTimeout(close, ENROL.doneFallbackMs);  // normally it closes a moment after ARVEX's last line
      }
      paint(instant);
    }

    function onState(next) {
      state = next;
      if (!model) return;
      if (model.phase === "done") {
        if (next === "speaking") sawSpeaking = true;
        else if (next === "idle" && sawSpeaking) {
          clearTimeout(closeTimer);
          closeTimer = setTimeout(close, ENROL.doneDelayMs);
        }
      }
      paint(false);
    }

    function onLevel(value) {
      target = Math.max(0, Math.min(1, Number(value) || 0));
    }

    /** Space/Enter, R and Esc while the card is open. Returns true if the key was used. */
    function key(e) {
      if (!model) return false;
      const live = describe(model, state);
      const has = (action) => live.buttons.some((b) => b.action === action && !b.disabled);
      if (e.key === "Escape") {
        act(has("cancel") ? "cancel" : "close");
      } else if (e.target && e.target.tagName === "BUTTON") {
        return true;  // Space and Enter press the focused button
      } else if (e.code === "Space" || e.key === "Enter") {
        e.preventDefault();
        const action = ["record", "more"].find(has);
        if (action) act(action);
      } else if ((e.key === "r" || e.key === "R") && has("redo")) {
        act("redo");
      }
      return true;  // the card owns the keyboard while it is open
    }

    dropUpload(root, deps);

    return { apply, onState, onLevel, key, close, isOpen: () => !!model, statusLabel: (label) => `Learning your voice · ${label}` };
  }

  const api = { create, reduce, describe, smooth, litSegments, refuseFile, ENROL };
  if (typeof window !== "undefined") window.ArvexEnrol = api;
  if (typeof module !== "undefined" && module.exports) module.exports = api;  // node, for the tests
})();
