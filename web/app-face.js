/* The face design switch and the `face` wrapper, for app.js (moved out of app.js, #1780). Also makes the layout. */
(function () {
"use strict";

function create({ $, params, send }) {
  // ---- face design ------------------------------------------------------
  // Several face designs can draw on the canvas (window.ArvexFaces). The one shown
  // is ?face=<name> if given, otherwise ARVEX_FACE from the backend, otherwise
  // "contour". V cycles through the designs that are built. A switch keeps the
  // current state, so ARVEX carries on mid-sentence in the new look.
  const DESIGNS = window.ArvexFaces || { contour: window.ArvexFace };
  // Found by comparing names, never by indexing with a name from a message or the URL, so nothing on
  // Object.prototype can be reached and only real classes are built (CodeQL unvalidated-dynamic-method-call).
  const DESIGN_CLASSES = Object.entries(DESIGNS).filter(([, Design]) => typeof Design === "function");
  const designClass = (name) => (DESIGN_CLASSES.find(([known]) => known === name) || [])[1];
  const built = (name) => Boolean(designClass(name));
  // A ?face= that names no built design (an old bookmark, a typo) is dropped, so ARVEX_FACE still applies.
  if (params.has("face") && !built(params.get("face"))) {
    console.warn(`ARVEX: no face design called "${params.get("face")}", ignoring it`);
    params.delete("face");
    history.replaceState(null, "", params.size ? `${location.pathname}?${params}` : location.pathname);
  }
  const urlFace = params.get("face");
  let shown = null;
  let design = "";
  const last = { confirming: false, state: "idle", mic: 0, speech: 0, paused: false, trails: true, layout: "desk",
                 palette: null };
  function useDesign(name, remember) {
    if (!built(name)) {
      console.warn(`ARVEX: face design "${name}" isn't built yet, showing contour`);
      name = "contour";
    }
    const Design = designClass(name);
    if (name === design || !Design) return;
    if (shown && shown.destroy) shown.destroy();
    shown = new Design($("face"));
    shown.paused = last.paused;
    design = name;
    shown.setState(last.state);
    if (shown.setConfirming) shown.setConfirming(last.confirming);
    shown.setMicLevel(last.mic);
    shown.setSpeechLevel(last.speech);
    if (shown.setLayout) shown.setLayout(last.layout);
    if (shown.setPalette) shown.setPalette(last.palette, true);  // a new face keeps the theme, at once (#1239)
    document.body.dataset.face = name;
    queueMicrotask(() => send({ type: "face_shown", face: name }));  // so ARVEX knows which face it wears
    if (remember) {
      // Keep it in the address bar, so a reload shows the same design.
      params.set("face", name);
      history.replaceState(null, "", `${location.pathname}?${params}`);
    }
  }
  const face = {
    setState(s) { last.state = s; shown.setState(s); },
    setMicLevel(v) { last.mic = v; shown.setMicLevel(v); layout.mic(v); },
    setConfirming(on) { last.confirming = !!on; if (shown.setConfirming) shown.setConfirming(on); },
    setSpeechLevel(v) { last.speech = v; shown.setSpeechLevel(v); layout.speech(v); },
    setLayout(name) { last.layout = name; if (shown && shown.setLayout) shown.setLayout(name); },
    // A theme's palette (slot -> [r, g, b], from web/app-theme.js), or null for today's look (#1239).
    setPalette(p) { last.palette = p || null; if (shown && shown.setPalette) shown.setPalette(last.palette); },
    replayIntro(fromSand) { if (shown.replayIntro) shown.replayIntro(fromSand); },
    // A window moved to another screen (#1213): the design draws the trail, unless "window trails" is off.
    windowMoved(msg) { if (last.trails && shown.windowMoved) shown.windowMoved(msg); },
    get trails() { return last.trails; },
    set trails(on) { last.trails = !!on; },
    // Hidden for the sand: the design draws nothing (#670). This must reach the design itself; set on
    // this wrapper alone, it did nothing and the hidden face kept drawing at full size.
    set paused(on) { last.paused = !!on; shown.paused = !!on; },
    get paused() { return last.paused; },
    get design() { return design; },
    use(name) { useDesign(name, true); },
    next() {
      const names = Object.keys(DESIGNS);
      useDesign(names[(names.indexOf(design) + 1) % names.length], true);
    },
  };
  // The layout (#83): desk, or tv to read from the sofa. ?layout= beats ARVEX_FACE_LAYOUT; D switches it.
  const layout = window.ArvexLayout.create({ doc: document, url: params.get("layout"), send,
                                             onChange: (name) => face.setLayout(name) });
  useDesign(urlFace || "contour", false);

  return { face, layout, useDesign, shown: () => shown };
}

(window.ArvexApp = window.ArvexApp || {}).face = { create };
})();
