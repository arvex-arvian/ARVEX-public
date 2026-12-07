/* ARVEX's voice: the clip queue, the level meter and the click to enable sound, for app.js (moved out of app.js, #1780). */
(function () {
"use strict";

function create({ $, send, face, demoMode }) {
  // ---- audio --------------------------------------------------------------
  const AudioCtx = window.AudioContext || window.webkitAudioContext;
  const audio = new AudioCtx();
  const analyser = audio.createAnalyser();
  analyser.fftSize = 1024;
  analyser.smoothingTimeConstant = 0.6;
  analyser.connect(audio.destination);
  const samples = new Uint8Array(analyser.fftSize);

  const queue = [];
  let current = null;   // { id, source }

  function enqueueAudio(msg) {
    queue.push(msg);
    if (!current) playNext();
  }

  async function playNext() {
    const msg = queue.shift();
    if (!msg) { current = null; return; }
    current = { id: msg.id, source: null };
    try {
      if (audio.state === "suspended") {
        // Without a click, resume() can stay pending forever. Skip the clip so the backend moves on.
        const resumed = await Promise.race([
          audio.resume().then(() => true, () => false),
          new Promise((resolve) => setTimeout(() => resolve(false), 500)),
        ]);
        if (!resumed || audio.state !== "running") {
          checkAudioUnlocked();
          throw new Error("sound is blocked until the page is clicked");
        }
      }
      // Only ever our own clip path, rebuilt from the id: a message can't point the fetch anywhere else.
      const clip = typeof msg.url === "string" && /^\/audio\/([\w-]+)$/.exec(msg.url);
      if (!clip) throw new Error("unexpected audio url");
      const response = await fetch(`/audio/${encodeURIComponent(clip[1])}`);
      if (!response.ok) throw new Error(`audio ${response.status}`);
      const buffer = await audio.decodeAudioData(await response.arrayBuffer());
      if (!current || current.id !== msg.id) return; // stopped meanwhile
      const source = audio.createBufferSource();
      source.buffer = buffer;
      source.connect(analyser);
      current.source = source;
      source.onended = () => finish(msg.id);
      source.start();
      send({ type: "playing", id: msg.id });  // barge-in waits for this: fetching and decoding can be slow
    } catch (err) {
      console.warn("ARVEX audio failed", err);
      finish(msg.id);
    }
  }

  function finish(id) {
    send({ type: "played", id });
    if (current && current.id === id) {
      current = null;
      playNext();
    }
  }

  function stopAudio() {
    queue.length = 0;
    if (current && current.source) {
      const source = current.source;
      source.onended = null;
      try { source.stop(); } catch { /* already stopped */ }
    }
    current = null;
    face.setSpeechLevel(0);
  }

  // Measure how loud ARVEX's voice is right now to drive the mouth and pulse.
  function meter() {
    if (current && current.source) {
      analyser.getByteTimeDomainData(samples);
      let sum = 0;
      for (let i = 0; i < samples.length; i++) {
        const s = (samples[i] - 128) / 128;
        sum += s * s;
      }
      const rms = Math.sqrt(sum / samples.length);
      face.setSpeechLevel(Math.min(1, rms * 4.5));
    } else if (!demoMode) {
      face.setSpeechLevel(0);
    }
    requestAnimationFrame(meter);
  }
  requestAnimationFrame(meter);

  // Browsers block sound until the page is clicked, unless launched with autoplay allowed.
  function checkAudioUnlocked() {
    $("activate").hidden = demoMode || audio.state !== "suspended";
  }
  async function unlockAudio() {
    try { await audio.resume(); } catch { /* ignore */ }
    checkAudioUnlocked();
  }
  audio.onstatechange = checkAudioUnlocked;
  setTimeout(checkAudioUnlocked, 300);
  $("activate").addEventListener("click", (e) => { e.stopPropagation(); unlockAudio(); });

  return { enqueueAudio, stopAudio, unlockAudio };
}

(window.ArvexApp = window.ArvexApp || {}).audio = { create };
})();
