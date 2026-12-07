/* ARVEX on the iPhone: the PC's face, full screen, talking to ARVEX through the phone server
 * (arvex/phone.py). The device token from pairing lives in this app's own storage and goes in
 * the first WebSocket message and an Authorization header, never in a URL.
 *
 * The page's script is split by feature into web/phone/phone-*.js (moved out of phone.js, #1860), loaded in
 * order by index.html with phone.js last. This first part makes window.ArvexPhone, which the parts share:
 * a part reads names from earlier parts once at the top, and shared state and later parts' names through P. */
(function () {
  "use strict";

  const P = window.ArvexPhone = {};

  const $ = (id) => document.getElementById(id);
  const TOKEN_KEY = "arvex-phone-token";

  const store = {
    get(key) { try { return localStorage.getItem(key); } catch { return null; } },
    set(key, value) { try { localStorage.setItem(key, value); } catch { /* private mode */ } },
    remove(key) { try { localStorage.removeItem(key); } catch { /* private mode */ } },
  };

  // ---- face: the same designs as the PC ------------------------------------------
  const DESIGNS = window.ArvexFaces || {};
  // Found by comparing names, never by indexing with a name from a message, so nothing on
  // Object.prototype can be reached and only real classes are built (CodeQL unvalidated-dynamic-method-call).
  const DESIGN_CLASSES = Object.entries(DESIGNS).filter(([, Design]) => typeof Design === "function");
  const designClass = (name) => (DESIGN_CLASSES.find(([known]) => known === name) || [])[1];
  P.shown = null;
  let design = "";
  const last = { state: "idle", mic: 0, speech: 0 };
  function useDesign(name) {
    if (!designClass(name)) name = "contour";
    const Design = designClass(name);
    if (name === design || !Design) return;
    if (P.shown && P.shown.destroy) P.shown.destroy();
    P.shown = new Design($("face"));
    P.shown.paused = document.body.classList.contains("held");  // a design switched in during the sand stays hidden
    design = name;
    P.shown.setState(last.state);
    P.shown.setMicLevel(last.mic);
    P.shown.setSpeechLevel(last.speech);
  }
  const face = {
    setState(s) { last.state = s; if (P.shown) P.shown.setState(s); },
    setMicLevel(v) { last.mic = v; if (P.shown) P.shown.setMicLevel(v); },
    setSpeechLevel(v) { last.speech = v; if (P.shown) P.shown.setSpeechLevel(v); },
    next() {
      const names = Object.keys(DESIGNS);
      useDesign(names[(names.indexOf(design) + 1) % names.length]);
    },
  };
  useDesign("contour");

  const STATUS = {
    idle: "Standing by", listening: "Listening", thinking: "Thinking",
    speaking: "Speaking", notes: "Taking notes", sleeping: "Sleeping",
  };
  P.needsTap = false;  // iOS starts the mic and sound only after a tap
  P.introWaiting = false;  // the startup waits, the face held black, for the first tap
  const setStatus = (text) => {
    if (P.introWaiting) text = "Tap to start ARVEX";
    else if (P.needsTap && text !== "Reconnecting to ARVEX") text = "Tap the screen to start listening";
    $("status").textContent = text;
  };

  // ---- toolbars: hidden until asked for -----------------------------------------
  // Only the face, its status line and subtitles show. "ARVEX, open toolbars" (or a double tap)
  // brings back the bar and the message box; "close toolbars" (or another double tap) hides them.
  function setToolbars(open) { document.body.classList.toggle("toolbars", open); }
  let tappedAt = 0;
  document.addEventListener("pointerup", (e) => {
    if (e.target.closest("button, input, .pair")) return;
    const now = Date.now();
    if (now - tappedAt < 350) {
      setToolbars(!document.body.classList.contains("toolbars"));
      tappedAt = 0;
    } else {
      tappedAt = now;
    }
  }, { passive: true });

  // iOS reports the full screen size only after a home screen app has opened: measure the face again.
  const remeasure = () => window.dispatchEvent(new Event("resize"));
  window.addEventListener("load", () => setTimeout(remeasure, 400));
  window.addEventListener("orientationchange", () => setTimeout(remeasure, 400));

  Object.assign(P, { $, TOKEN_KEY, store, useDesign, face, last, STATUS, setStatus, setToolbars });
})();
