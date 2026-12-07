/* The face's layout (#83): "desk", the normal size, or "tv", big enough to read from the sofa at about 3 m.
   The sizes are the tokens under body[data-layout="tv"] in style.css; this file only picks the layout, fades
   the text in after a switch and gives the TV state halo the mic and voice levels.
   Which layout: ?layout=tv or ?layout=desk beats ARVEX_FACE_LAYOUT (an unknown value is ignored), but a switch
   Dilshan asked for this session ("TV mode", D) beats both: the backend's `layout` message says `switched`. */
(function () {
  "use strict";

  const LAYOUTS = ["desk", "tv"];
  const FADE_MS = 250;             // the text fades in after a switch; its size never animates
  const FADED = ".hud, .timers, .list-card.on";
  const LEVEL_STEP = 0.02;         // the halo is restyled only when a level moves this much
  const LEVEL_PROP = { mic: "--mic", speech: "--speech" };
  const known = (name) => LAYOUTS.includes(name);

  /** `url` is ?layout= from the address bar (or null), `send` sends one message to ARVEX, `onChange(layout)` is
      called with the first layout and on every switch. */
  function create({ doc, url, send, onChange }) {
    const pinned = known(url) ? url : null;
    const halo = doc.getElementById("state-halo");
    const levels = { mic: -1, speech: -1 };
    const view = doc.defaultView || window;
    let layout = "";

    function fadeIn(el) {
      if (typeof el.animate !== "function") return;
      const to = view.getComputedStyle(el).opacity;  // its own opacity, so nothing hidden flashes up
      if (!(Number(to) > 0)) return;
      el.animate([{ opacity: 0 }, { opacity: to }], { duration: FADE_MS, easing: "ease-out" });
    }

    function show(next, fade) {
      if (!known(next) || next === layout) return;
      layout = next;
      doc.body.dataset.layout = next;
      levels.mic = levels.speech = -1;  // written afresh the next time they come
      if (fade) doc.querySelectorAll(FADED).forEach(fadeIn);
      if (onChange) onChange(next);
    }

    function level(kind, value) {
      if (layout !== "tv" || !halo) return;  // the halo only shows in tv: desk does no extra work
      const v = Math.round(Math.min(1, Math.max(0, Number(value) || 0)) / LEVEL_STEP) * LEVEL_STEP;
      if (v === levels[kind]) return;
      levels[kind] = v;
      halo.style.setProperty(LEVEL_PROP[kind], v.toFixed(2));
    }

    show(pinned || "desk", false);
    return {
      get layout() { return layout; },
      /** The backend's {type: "layout", layout, switched}. */
      apply(msg) {
        if (!msg || !known(msg.layout)) return;
        if (pinned && msg.switched !== true) return;  // ?layout= beats the setting, not a switch Dilshan asked for
        show(msg.layout, true);
      },
      /** D on the face: switch at once and silently, then tell ARVEX so its own settings stay right. */
      toggle() {
        show(layout === "tv" ? "desk" : "tv", true);
        send({ type: "layout", layout });
      },
      mic(value) { level("mic", value); },
      speech(value) { level("speech", value); },
    };
  }

  window.ArvexLayout = { create, LAYOUTS };
})();
