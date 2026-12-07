/* The phone page's heard sentences: where one ends, made into a WAV clip and sent to ARVEX (moved out of phone.js,
 * #1860). phone-mic.js, next, does the hearing. */
(function () {
  "use strict";

  const P = window.ArvexPhone;
  const { $, face, setStatus, showError, events } = P;
  const RATE = 16000;            // what the PC's speech recognition takes
  const mic = $("mic");
  P.sending = false;

  // ---- where a sentence ends, learnt from the room (#1970) -----------------------------
  // Speech is a block `threshold` times louder than the room. The room is the median level of the last 3 s heard
  // between sentences, like the PC's NoiseFloor (arvex/audio_noise.py), not a fixed level. A sentence still
  // going after `relearnMs` at a steady level (its last 3 s: 80th percentile under `steady` times the 20th) is
  // the room getting louder (a fan): that becomes the room, so it ends instead of running to the 15 s cap.
  // Speech rises and falls far more than that, so a long request is never cut and never becomes the room.
  const VAD = { threshold: 3, minRms: 0.015, silenceMs: 700, roomMs: 3000, relearnMs: 4000, minRoomBlocks: 5,
    steady: 1.5 };
  const median = (xs, at = 0.5) => [...xs].sort((a, b) => a - b)[Math.floor((xs.length - 1) * at)];
  function createVad(cfg = VAD) {
    const room = [];             // levels heard between sentences, the last roomMs
    let levels = [];             // this sentence's levels, the last roomMs
    const vad = { floor: 0.01, speaking: false, speechMs: 0, quietMs: 0, ms: 0 };
    const keep = (list, ms) => { while (list.length > 1 && list.length * ms > cfg.roomMs) list.shift(); };
    vad.reset = () => { vad.speaking = false; levels = []; };  // the counters stay, for the sentence just ended
    // One block's level -> "quiet", "start", "speech" or "end" (after silenceMs of quiet).
    vad.push = (rms, ms) => {
      const loud = rms > Math.max(cfg.minRms, vad.floor * cfg.threshold);
      if (!vad.speaking) {
        if (loud) {
          Object.assign(vad, { speaking: true, speechMs: 0, quietMs: 0, ms });
          levels = [rms];
          return "start";
        }
        room.push(rms);
        keep(room, ms);
        if (room.length >= cfg.minRoomBlocks) vad.floor = median(room);
        return "quiet";
      }
      vad.ms += ms;
      levels.push(rms);
      keep(levels, ms);
      if (loud) { vad.speechMs += ms; vad.quietMs = 0; } else vad.quietMs += ms;
      if (vad.quietMs >= cfg.silenceMs) { vad.reset(); return "end"; }
      if (vad.ms >= cfg.relearnMs && median(levels, 0.8) < cfg.steady * median(levels, 0.2)) {
        vad.floor = Math.max(vad.floor, median(levels, 0.2));
        room.splice(0, room.length, ...levels);
      }
      return "speech";
    };
    return vad;
  }

  function downsample(samples, rate) {
    const step = rate / RATE;
    const out = new Float32Array(Math.floor(samples.length / step));
    for (let i = 0; i < out.length; i++) {
      const from = Math.floor(i * step);
      const to = Math.min(samples.length, Math.floor((i + 1) * step));
      let total = 0;
      for (let j = from; j < to; j++) total += samples[j];
      out[i] = total / Math.max(1, to - from);
    }
    return out;
  }

  function wav(blocks) {
    const count = blocks.reduce((n, b) => n + b.length, 0);
    const view = new DataView(new ArrayBuffer(44 + count * 2));
    const text = (at, s) => { for (let i = 0; i < s.length; i++) view.setUint8(at + i, s.charCodeAt(i)); };
    text(0, "RIFF"); view.setUint32(4, 36 + count * 2, true); text(8, "WAVE");
    text(12, "fmt "); view.setUint32(16, 16, true); view.setUint16(20, 1, true); view.setUint16(22, 1, true);
    view.setUint32(24, RATE, true); view.setUint32(28, RATE * 2, true); view.setUint16(32, 2, true);
    view.setUint16(34, 16, true); text(36, "data"); view.setUint32(40, count * 2, true);
    let at = 44;
    for (const block of blocks) {
      for (let i = 0; i < block.length; i++, at += 2) {
        view.setInt16(at, Math.max(-1, Math.min(1, block[i])) * 0x7fff, true);
      }
    }
    return new Blob([view.buffer], { type: "audio/wav" });
  }

  // ---- how long a turn took: the end of speech to ARVEX's first word on this phone (#1970) ----
  // Numbers only, for the log (voice_latency in arvex/phone_events.py). None when nothing plays here in time.
  const LATENCY_WAIT_MS = 60000;
  let timing = null;             // { spokeAt, replyMs } from a request until its first clip starts
  let playedAt = 0;              // when ARVEX's voice last started here: a reply can start before its HTTP answer
  const logLatency = (at, t) => {
    const total = at - t.spokeAt;
    if (total <= LATENCY_WAIT_MS) events.record("voice_latency", { total_ms: total, reply_ms: t.replyMs });
  };
  P.voiceStarted = () => {
    playedAt = Date.now();
    if (timing) logLatency(playedAt, timing);
    timing = null;
  };

  // mode: "wake" (hands-free: the PC keeps it only after "ARVEX"), "direct" (after Talk or "ARVEX" on its own),
  // or "follow" (just after a reply, #1970: it may have been the room, so an empty one is dropped quietly).
  // tailMs: the quiet already waited before the sentence counted as ended.
  async function sendVoice(blob, mode, tailMs = 0) {
    const spoken = mode !== "wake";
    const sentAt = Date.now();
    const windowEnds = mode === "follow" ? P.directUntil : 0;  // a cough in the follow-up window keeps the rest of it
    let asked = false;
    let empty = false;
    P.sending = true;
    P.followUp = "sent";  // its reply can start before this answer: phone-handsfree.js waits for it
    P.followUpAt = sentAt;
    timing = null;
    if (spoken) {
      P.directUntil = Infinity;
      mic.disabled = true;
      setStatus("Processing");
      face.setState("thinking");
    }
    let body = {};
    try {
      const url = { wake: "/api/voice?listen=wake", follow: "/api/voice?listen=follow" }[mode] || "/api/voice";
      const response = await fetch(url, {
        method: "POST",
        headers: { Authorization: `Bearer ${P.token}`, "Content-Type": "audio/wav" },
        body: blob,
      });
      body = await response.json().catch(() => ({}));
      if (!response.ok && (spoken || response.status === 503)) showError(body.error || "That didn't work. Try again.");
      else if (mode === "direct" && response.ok && !body.text) showError("I didn't catch that.");
      else if (body.near) showError('I didn\'t catch that. Say "ARVEX" first, then your request.', true);
      asked = response.ok && !!body.text;
      empty = response.ok && !body.text && !body.awake;
      const t = { spokeAt: sentAt - tailMs, replyMs: Date.now() - sentAt };
      if (asked && playedAt >= sentAt) logLatency(playedAt, t);  // its first word already played
      else if (asked) timing = t;
    } catch {
      if (spoken) showError("Can't reach ARVEX. Check Tailscale is connected.");
    } finally {
      if (!asked) P.followUp = "";  // nothing went to ARVEX, so no reply to follow up
      P.sending = false;
      mic.disabled = false;
      if (spoken) P.endDirect();
      if (body.awake) P.beginDirect();  // "ARVEX" on its own: listening for the rest
      else if (empty && P.handsFree && windowEnds > Date.now() && document.visibilityState === "visible") {
        P.beginDirect(windowEnds - Date.now(), "follow");
      }
    }
  }

  Object.assign(P, { createVad, downsample, wav, sendVoice });
})();
