/* The phone page's listening: the mic, hands-free or after Talk (moved out of phone.js, #1860).
 * phone-handsfree.js, next, has the Hands-free switch, the screen lock, the listening dot and the follow-up. */
(function () {
  "use strict";

  const P = window.ArvexPhone;
  const { $, face, STATUS, setStatus, events, showError, downsample, wav, sendVoice, createVad } = P;

  // ---- listening: hands-free, like the PC's mic ---------------------------------------
  // The phone hears speech itself and sends each sentence to the PC, whose speech recognition keeps
  // only what starts with "ARVEX" and drops the rest. Talk (or "ARVEX" on its own) sends the next
  // sentence without the wake word. Nothing is heard while ARVEX is thinking or speaking, nor for
  // ECHO_TAIL_MS after, so the end of its own voice in the room isn't taken for Dilshan's (#1970).
  const PRE_ROLL_MS = 500;       // kept from just before speech starts, so "ARVEX" isn't clipped
  const MIN_SPEECH_MS = 300;     // shorter is a cough or a tap, not speech
  const MAX_CLIP_MS = 15000;     // HANDS_FREE_SECONDS in arvex/phone.py
  const AWAKE_MS = 8000;         // after "ARVEX" on its own, or Talk: time to say the rest
  const ECHO_TAIL_MS = 300;      // deaf this long after ARVEX stops thinking or speaking
  const mic = $("mic");
  P.handsFree = false;           // phone-handsfree.js sets it from this phone's saved choice
  let micStream = null;
  let micNode = null;
  let direct = false;            // the next sentence goes without the wake word
  P.directUntil = 0;
  P.directKind = "";             // "talk" (Talk, or "ARVEX" on its own) or "follow" (after a reply, #1970)
  const vad = createVad();       // where a sentence ends, learnt from the room (phone-clip.js)
  let deafAt = 0;                // when the mic last wasn't allowed to hear
  let preRoll = [];
  let clip = null;               // { blocks, ms } while someone is speaking
  if (!(navigator.mediaDevices && navigator.mediaDevices.getUserMedia)) mic.hidden = true;  // needs the https address

  function canHear() {
    return P.linkOnline && !P.sending && !P.current && !P.music && $("pair").hidden && document.visibilityState === "visible"
      && arvexState() !== "thinking" && arvexState() !== "speaking";
  }
  const arvexState = () => document.body.dataset.state || "idle";

  let starting = null;  // one mic at a time, however many events ask for it
  function startListening() {
    if (!starting) starting = openMic().finally(() => { starting = null; });
    return starting;
  }

  let micRefused = false;  // say "allow the mic" once, not on every return to the app
  async function openMic() {
    if ((!P.handsFree && !direct) || !$("pair").hidden || !navigator.mediaDevices) {
      P.needsTap = false;
      return;
    }
    if (!P.audio) P.unlockAudio();
    P.needsTap = !P.audio || P.audio.state !== "running";
    if (P.needsTap) {
      setStatus($("status").textContent);
      P.showHandsFree();
      return;
    }
    const live = micStream && micStream.getAudioTracks().some((t) => t.readyState === "live");
    if (live && micNode) return;
    stopListening();
    try {
      micStream = await navigator.mediaDevices.getUserMedia({
        audio: { echoCancellation: true, noiseSuppression: true, autoGainControl: true },
      });
    } catch (err) {
      micStream = null;
      if (!micRefused) {
        // The error's name only: its message can hold the mic's label.
        const name = err && typeof err.name === "string" ? err.name : "unknown";
        events.record(name === "NotAllowedError" || name === "SecurityError" ? "mic_denied" : "mic_error",
          { reason: name });
        showError("ARVEX needs the microphone. Allow it in Settings, then tap the screen.");
      }
      micRefused = true;
      return;
    }
    micRefused = false;
    // iOS can end the mic on its own (Stop on Safari's recording prompt, a call): say so, and
    // open it again on the next tap, instead of looking ready while hearing nothing (#833).
    const stream = micStream;
    stream.getAudioTracks().forEach((t) => t.addEventListener("ended", () => {
      if (micStream !== stream) return;
      events.record("mic_error", { reason: "track-ended" });
      stopListening();
      P.needsTap = P.handsFree || direct;
      if (direct) endDirect();
      if (P.linkOnline) setStatus(STATUS[arvexState()] || "Standing by");
      P.showHandsFree();
    }));
    const source = P.audio.createMediaStreamSource(micStream);
    micNode = P.audio.createScriptProcessor(4096, 1, 1);
    const silent = P.audio.createGain();
    silent.gain.value = 0;
    micNode.onaudioprocess = (e) => hear(e.inputBuffer.getChannelData(0), e.inputBuffer.duration * 1000);
    source.connect(micNode);
    micNode.connect(silent);
    silent.connect(P.audio.destination);  // iOS only runs the node when it leads somewhere
    if (P.linkOnline) setStatus(STATUS[arvexState()] || "Standing by");
    P.showHandsFree();
    P.holdScreen();  // again inside the tap that opened the mic, in case iOS refused it without one
  }

  function stopListening() {
    if (micNode) { micNode.onaudioprocess = null; try { micNode.disconnect(); } catch { /* gone */ } }
    if (micStream) micStream.getTracks().forEach((t) => t.stop());
    micNode = null;
    micStream = null;
    clip = null;
    preRoll = [];  // nothing heard before the wake word is kept
    vad.reset();
    P.showHandsFree();
  }

  // Called about every 90 ms with the newest block of sound.
  function hear(samples, ms) {
    if (direct && !clip && Date.now() > P.directUntil) endDirect();
    if (!canHear() || (!P.handsFree && !direct)) {
      deafAt = Date.now();
      clip = null;
      preRoll = [];
      vad.reset();
      P.showHandsFree();
      return;
    }
    if (Date.now() - deafAt < ECHO_TAIL_MS) return;
    P.replyHeard();  // a reply to this phone has played: maybe the follow-up (phone-handsfree.js)
    let sum = 0;
    for (let i = 0; i < samples.length; i++) sum += samples[i] * samples[i];
    const rms = Math.sqrt(sum / samples.length);
    const block = downsample(samples, P.audio.sampleRate);
    if (direct) face.setMicLevel(Math.min(1, rms * 8));
    P.showHandsFree(direct ? rms : 0);
    const heard = vad.push(rms, ms);
    if (!clip) {
      preRoll.push(block);
      if (preRoll.length * ms > PRE_ROLL_MS) preRoll.shift();
      if (heard !== "start") return;
      clip = { blocks: preRoll, ms: preRoll.length * ms };
      preRoll = [];
      return;
    }
    clip.blocks.push(block);
    clip.ms += ms;
    if (heard === "end" || clip.ms >= MAX_CLIP_MS) {
      const done = clip;
      clip = null;
      const tailMs = heard === "end" ? vad.quietMs : 0;
      vad.reset();
      if (vad.speechMs >= MIN_SPEECH_MS) {
        sendVoice(wav(done.blocks), direct ? (P.directKind === "follow" ? "follow" : "direct") : "wake", tailMs);
      }
    }
  }

  function beginDirect(ms = AWAKE_MS, kind = "talk") {
    direct = true;
    P.directKind = kind;
    P.directUntil = Date.now() + ms;
    mic.setAttribute("aria-pressed", "true");
    mic.textContent = "Listening";
    setStatus("Listening");
    face.setState("listening");
    P.showHandsFree();
  }

  function endDirect() {
    direct = false;
    P.directKind = "";
    mic.setAttribute("aria-pressed", "false");
    mic.textContent = "Talk";
    face.setMicLevel(0);
    face.setState(arvexState() === "sleeping" ? "idle" : arvexState());
    if (P.linkOnline) setStatus(STATUS[arvexState()] || "Standing by");
    if (!P.handsFree) stopListening();
    P.showHandsFree();
  }

  mic.addEventListener("click", () => {
    P.unlockAudio();
    if (direct) { endDirect(); return; }
    P.stopAudio("barge-in");  // don't hear ARVEX's own voice
    beginDirect();
    startListening();
  });

  Object.assign(P, {
    arvexState, startListening, stopListening, beginDirect, endDirect, canHear,
    isDirect: () => direct, micLive: () => !!micNode,
  });
})();
