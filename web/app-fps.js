/* The frame-rate counter and report (?fps or P), for app.js (moved out of app.js, #1780). */
(function () {
"use strict";

function create({ params, send, face, shown: shownNow }) {
  // ---- frame rate ---------------------------------------------------------------
  // With ?fps (ARVEX started with --debug) or after pressing P, the face's frame rate and quality
  // step show in the corner, and ARVEX's log gets them once a minute: a before and after number
  // for a smoother face on the real PC.
  const fpsMeter = document.createElement("div");
  fpsMeter.className = "fps-meter";
  fpsMeter.hidden = !params.has("fps");
  document.body.appendChild(fpsMeter);
  const STALL_MS = 400;
  let fpsFrames = 0, fpsFrom = 0, fpsSlowest = 0, fpsLastFrame = 0, fpsReportAt = 0, fpsRunning = false;
  // The counter runs only while it shows, so a hidden meter costs nothing.
  const fpsTick = (now) => {
    if (fpsMeter.hidden) { fpsRunning = false; return; }
    fpsFrames++;
    const gap = now - fpsLastFrame;
    fpsSlowest = Math.max(fpsSlowest, gap);
    fpsLastFrame = now;
    // A stall (the page or its graphics process blocked) is logged at once, with what the page was doing.
    if (gap > STALL_MS && !document.hidden) {
      send({ type: "fps", stall: Math.round(gap), held: document.body.classList.contains("held"),
        sandWait: document.body.classList.contains("sand-wait"), at: Date.now() });
    }
    if (now - fpsFrom >= 1000) {
      const fps = Math.round((fpsFrames * 1000) / (now - fpsFrom));
      const shown = shownNow();
      const quality = shown && typeof shown.quality === "number" ? shown.quality : null;
      const gpu = !!(shown && shown.points);
      fpsMeter.textContent = `${fps} fps · slowest ${Math.round(fpsSlowest)} ms` +
        (quality === null ? "" : ` · quality ${quality}`) + (gpu ? " · GPU" : "");
      if (now >= fpsReportAt && !document.hidden) {
        send({ type: "fps", fps, slowest: Math.round(fpsSlowest), quality, gpu, face: face.design });
        fpsReportAt = now + 60000;
      }
      fpsFrames = 0;
      fpsFrom = now;
      fpsSlowest = 0;
    }
    requestAnimationFrame(fpsTick);
  };
  const startFps = () => {
    fpsFrames = 0;
    fpsFrom = fpsLastFrame = performance.now();
    fpsSlowest = 0;
    fpsReportAt = fpsFrom + 60000;
    if (!fpsRunning) { fpsRunning = true; requestAnimationFrame(fpsTick); }
  };
  if (!fpsMeter.hidden) startFps();

  return { fpsMeter, startFps };
}

(window.ArvexApp = window.ArvexApp || {}).fps = { create };
})();
