/* The face waiting for the sand across all screens, for app.js (moved out of app.js, #1780). */
(function () {
"use strict";

function create({ params, face }) {
  // ?at=<epoch ms>: across all screens the face waits, black, for the sand from the other screens
  // (stream.js draws it arriving here), then forms where the sand ends.
  const fromSand = !!(window.ArvexSand && window.ArvexSand.arrival() !== null);  // stream.js took the sand
  const holdMs = Number(params.get("at")) - Date.now();
  if (holdMs > 0 && holdMs < 20000) {
    document.body.classList.add("held");
    face.paused = true;  // the hidden face drawing at full size starved the sand on a laptop graphics chip
    setTimeout(() => {
      document.body.classList.remove("held");
      face.paused = false;
      face.replayIntro(fromSand);
    }, holdMs);
  }

  // Waking across all screens: the face stays hidden while the sand sweeps the other screens
  // again, then forms as it flows in. ARVEX still listens meanwhile; captions stay visible.
  const START_WAIT_MS = 120000;  // ?wait=1: the wake show (dark, desk, sand) tells the face when to form
  const SAND_WAIT_MS = 12000;  // if the sweep never comes (a screen failed to open), form anyway
  let sandTimer = null;
  let sandDue = 0;  // when a sweep already on its way reaches the face
  let waking = false;  // a wake is waiting for its sand
  function waitForSand(ms, sand) {
    if (!sand && sandDue > Date.now()) return;  // the sand's own timing wins
    clearTimeout(sandTimer);
    waking = true;
    document.body.classList.add("sand-wait");
    face.paused = true;
    sandTimer = setTimeout(() => {
      waking = false;
      document.body.classList.remove("sand-wait");
      face.paused = false;
      face.replayIntro(sand);
    }, Math.max(0, ms));
  }
  function sandArrives(msg) {
    if (!waking) return;  // only a wake waits for the sand; never replay a face that is showing
    const ms = Number(msg.to) - Date.now();
    if (!(ms > 0 && ms < 20000) || !window.ArvexSand || !window.ArvexSand.play(msg)) {
      sandDue = 0;
      waitForSand(0, false);  // too late or can't draw it: just form now
      return;
    }
    sandDue = Number(msg.to);
    waitForSand(ms, true);
  }

  if (params.get("wait") === "1") {  // the joined wake show: the face comes last, after the sand
    waitForSand(START_WAIT_MS, false);
    const url = new URL(window.location.href);  // a reload later must not wait again
    url.searchParams.delete("wait");
    window.history.replaceState(null, "", url);
  }

  return { waitForSand, sandArrives, SAND_WAIT_MS };
}

(window.ArvexApp = window.ArvexApp || {}).sand = { create };
})();
