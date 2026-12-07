/* ARVEX's voice on the phone: the Sound chip, the audio context and the clip queue (moved out of phone.js, #1860).
 * phone.js adds the first tap's listener that unlocks it. */
(function () {
  "use strict";

  const P = window.ArvexPhone;
  const { $, store, face, last, events } = P;
  const SOUND_KEY = "arvex-phone-sound";

  // ---- ARVEX's voice on the phone ----------------------------------------------------
  // The PC speaks too; this only plays the same clips here. iOS needs a tap before any sound.
  P.soundOn = store.get(SOUND_KEY) !== "off";
  function showSound() {
    $("sound").textContent = P.soundOn ? "Sound on" : "Sound off";
    $("sound").setAttribute("aria-pressed", String(P.soundOn));
  }
  showSound();
  $("sound").addEventListener("click", () => {
    P.soundOn = !P.soundOn;
    store.set(SOUND_KEY, P.soundOn ? "on" : "off");
    if (P.soundOn) unlockAudio(); else stopAudio("stopped");
    showSound();
  });

  const AudioCtx = window.AudioContext || window.webkitAudioContext;
  P.audio = null;
  let analyser = null;
  let samples = null;
  function unlockAudio() {
    if (!AudioCtx) return;
    if (!P.audio) {
      const audio = P.audio = new AudioCtx();
      analyser = audio.createAnalyser();
      analyser.fftSize = 1024;
      analyser.smoothingTimeConstant = 0.6;
      analyser.connect(audio.destination);
      samples = new Uint8Array(analyser.fftSize);
      // A silent blip inside the tap is what lets iOS play sound later.
      const blip = audio.createBufferSource();
      blip.buffer = audio.createBuffer(1, 1, 22050);
      blip.connect(audio.destination);
      blip.start();
      // A call or Siri puts the context in WebKit's "interrupted" state and no clip's onended fires (#1099).
      let sessionTaken = false;
      audio.onstatechange = () => {
        if (audio.state === "interrupted") {
          sessionTaken = true;
          events.record("session_begin");
          cutOff("audio-session");
        } else if (audio.state === "running" && sessionTaken) {
          sessionTaken = false;
          events.record("session_end");
        } else if (audio.state === "suspended") {
          cutOff(document.visibilityState === "visible" ? "context-suspended" : "page-hidden");
        }
      };
    }
    if (P.audio.state !== "running") {
      P.audio.resume().then(() => P.startListening(), () => {});
    }
  }

  const queue = [];  // { id, data: Promise<ArrayBuffer|null> }
  P.current = null;

  function enqueueAudio(msg) {
    // Only ever our own clip path, rebuilt from the id: the pairing token never goes anywhere else.
    const clip = typeof msg.url === "string" && /^\/api\/audio\/([\w-]+)$/.exec(msg.url);
    if (!P.audio || !clip) return;
    // Fetch now: the PC lets go of the clip once its own face has played it.
    const data = fetch(`/api/audio/${encodeURIComponent(clip[1])}`, { headers: { Authorization: `Bearer ${P.token}` } })
      .then((r) => (r.ok ? r.arrayBuffer() : null))
      .catch(() => null);
    queue.push({ id: msg.id, data });
    if (!P.current) playNext();
  }

  async function playNext() {
    const item = queue.shift();
    if (!item) { P.current = null; return; }
    P.stopMusic();  // ARVEX's voice comes first
    P.current = { id: item.id, source: null, cut: false };
    let failed = "clip-missing";
    try {
      const bytes = await item.data;
      if (!bytes) throw new Error("clip gone");
      failed = "decode-failed";
      const buffer = await new Promise((resolve, reject) => P.audio.decodeAudioData(bytes, resolve, reject));
      if (!P.current || P.current.id !== item.id) return;  // stopped meanwhile
      const source = P.audio.createBufferSource();
      source.buffer = buffer;
      source.connect(analyser);
      P.current.source = source;
      const playing = P.current;
      source.onended = () => {
        if (!playing.cut) events.record("audio_end");  // a clip already logged as cut off doesn't also "end"
        finish(item.id);
      };
      source.start();
      events.record("audio_start");
      P.voiceStarted();  // the first word of a reply: how long the turn took (phone-clip.js)
    } catch {
      if (P.current && P.current.id === item.id) events.record("audio_interrupted", { reason: failed });
      finish(item.id);
    }
  }

  // A clip that was playing stopped before its end: say why, once per clip.
  function cutOff(reason) {
    if (!P.current || !P.current.source || P.current.cut) return;
    P.current.cut = true;
    events.record("audio_interrupted", { reason });
  }

  function finish(id) {
    if (P.current && P.current.id === id) {
      P.current = null;
      playNext();
    }
  }

  function stopAudio(reason) {  // reason: one of the audio reasons in arvex/phone_events.py
    P.stopMusic();
    queue.length = 0;
    cutOff(reason);
    if (P.current && P.current.source) {
      P.current.source.onended = null;
      try { P.current.source.stop(); } catch { /* already stopped */ }
    }
    P.current = null;
    face.setSpeechLevel(0);
  }

  // The mouth follows the voice: measured when it plays here, a gentle pulse when it's muted.
  function meter(now) {
    let level = 0;
    if (P.current && P.current.source && analyser) {
      analyser.getByteTimeDomainData(samples);
      let sum = 0;
      for (let i = 0; i < samples.length; i++) {
        const s = (samples[i] - 128) / 128;
        sum += s * s;
      }
      level = Math.min(1, Math.sqrt(sum / samples.length) * 4);
    } else if (last.state === "speaking") {
      level = 0.35 + 0.25 * Math.sin(now / 90) * Math.sin(now / 230);
    }
    face.setSpeechLevel(level);
    requestAnimationFrame(meter);
  }
  requestAnimationFrame(meter);

  Object.assign(P, { unlockAudio, enqueueAudio, stopAudio });
})();
