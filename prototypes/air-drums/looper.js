/* Air Drums record and loop (#1275). R starts recording the hits (and stops it), L plays the recording round and
   round under your playing (and stops it; pressed while recording, it ends the take and loops it), C clears it.
   Only the hits are kept (which drum, how hard, when), in memory: nothing is recorded from the camera or saved. The loop's length is from the first hit to the moment
   recording stopped, so stop it on the beat. */
(function (global) {
  "use strict";
  const MAX_NOTES = 2000;
  let notes = [], recording = false, started = 0, length = 0, timers = [], looping = false, replaying = false;

  function status(text) {
    const el = document.getElementById("msg");
    if (el) el.textContent = text;
  }

  // Called by the page for every hit, by hand or by the camera.
  function note(pad, v) {
    if (!recording || replaying || notes.length >= MAX_NOTES) return;
    const now = performance.now();
    if (!notes.length) started = now;
    notes.push({ name: pad.n, v, at: now - started });
  }

  function record() {
    if (recording) {
      recording = false;
      length = notes.length ? performance.now() - started : 0;
      status(notes.length ? `Recorded ${notes.length} hits. L plays the loop, C clears it.` : "Nothing recorded.");
      return;
    }
    stop();
    notes = []; length = 0; recording = true;
    status("Recording: play now. R again to stop.");
  }

  // A timeout that drops its own id once it fires, so `timers` holds only the ones still to come.
  function later(fn, ms) {
    const id = setTimeout(() => { timers = timers.filter((t) => t !== id); fn(); }, ms);
    timers.push(id);
  }

  function round(hit, pads) {
    for (const n of notes) {
      later(() => {
        const pad = pads.find((p) => p.n === n.name);
        if (!pad) return;
        replaying = true;
        try { hit(pad, n.v); } finally { replaying = false; }
      }, n.at);
    }
    later(() => { if (looping) round(hit, pads); }, Math.max(length, 250));
  }

  function loop() {
    if (looping) return stop();
    if (recording) record(); // L while recording ends the take first, so the loop has its length
    const drums = global.airDrums;
    if (!notes.length || !drums) return status("Nothing to loop yet: R records.");
    looping = true;
    round(drums.hit, drums.PADS);
    status("Looping. L stops it.");
  }

  function stop() {
    looping = false;
    timers.forEach(clearTimeout);
    timers = [];
  }

  function clear() {
    stop(); notes = []; length = 0; recording = false;
    status("Loop cleared.");
  }

  global.addEventListener("keydown", (e) => {
    if (e.repeat) return;
    const k = e.key.toLowerCase();
    if (k === "r") record(); else if (k === "l") loop(); else if (k === "c") clear();
  });

  global.drumLoop = { note, record, loop, stop, clear, get notes() { return notes.slice(); },
                      get looping() { return looping; }, get recording() { return recording; },
                      get timers() { return timers.length; } };
})(window);
