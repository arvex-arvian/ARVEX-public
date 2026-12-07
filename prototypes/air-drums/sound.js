/* Air Drums sound (#1278): better drums, quick to answer a hit.
   - Real samples when they are there: prototypes/air-drums/samples/manifest.json maps a drum to a WAV next to it
     (only licence-free ones, each noted with its source and licence in samples/SAMPLES.md). Without them, or while
     they load, the synthesised kit plays, so a hit is never silent.
   - Volume follows hit speed on a curve the ear hears as even (v^1.6), and harder hits are brighter too.
   - Snare buzz: the wires ring as band-passed noise with a short rattle after the crack.
   - Hi-hat open and closed: Q (or holding the pedal button) closes it; an open hat rings on until closed, and
     closing it chokes the ring with a short "chick", like a real pedal.
   - Low delay: an "interactive" AudioContext started on the first click or key, every sound starts at once
     (currentTime, nothing queued), and the samples are decoded before they are needed. */
(function (global) {
  "use strict";
  let ac = null, out = null, noiseBuf = null, muted = false, hatOpen = true, openHat = null;
  const samples = {};

  function context() {
    if (!ac) {
      ac = new (global.AudioContext || global.webkitAudioContext)({ latencyHint: "interactive" });
      out = ac.createGain();
      out.connect(ac.destination);
      noiseBuf = ac.createBuffer(1, ac.sampleRate, ac.sampleRate);
      const d = noiseBuf.getChannelData(0);
      for (let i = 0; i < d.length; i++) d[i] = Math.random() * 2 - 1;
      loadSamples();
    }
    if (ac.state === "suspended") ac.resume();
    return ac;
  }

  // Seconds from a hit to sound leaving the PC, as the browser reports it (shown on the page for testing).
  function latency() {
    return ac ? (ac.baseLatency || 0) + (ac.outputLatency || 0) : null;
  }

  async function loadSamples() {
    try {
      const reply = await fetch("samples/manifest.json");
      if (!reply.ok) return;
      const list = await reply.json();
      for (const [drum, file] of Object.entries(list)) {
        if (!/^[\w.-]+\.(wav|ogg|mp3)$/.test(file)) continue; // a plain file name next to the manifest only
        const data = await (await fetch("samples/" + file)).arrayBuffer();
        samples[drum] = await ac.decodeAudioData(data);
      }
    } catch (err) { /* no samples: the synthesised kit plays */ }
  }

  const level = (v) => Math.pow(Math.min(Math.max(v, 0.05), 1), 1.6);

  function env(node, t, gain, dur) {
    const g = ac.createGain();
    g.gain.setValueAtTime(gain, t);
    g.gain.exponentialRampToValueAtTime(0.001, t + dur);
    node.connect(g).connect(out);
    return g;
  }

  function noise(t, dur, type, freq, gain, q = 0.7) {
    const s = ac.createBufferSource();
    s.buffer = noiseBuf;
    const f = ac.createBiquadFilter();
    f.type = type; f.frequency.value = freq; f.Q.value = q;
    const g = env(s.connect(f), t, gain, dur);
    s.start(t); s.stop(t + dur);
    return { s, g };
  }

  function osc(t, f0, f1, dur, gain, type = "sine") {
    const o = ac.createOscillator();
    o.type = type;
    o.frequency.setValueAtTime(f0, t);
    o.frequency.exponentialRampToValueAtTime(f1, t + dur);
    env(o, t, gain, dur);
    o.start(t); o.stop(t + dur);
  }

  function sample(name, t, gain) {
    const buf = samples[name];
    if (!buf) return false;
    const s = ac.createBufferSource();
    s.buffer = buf;
    const g = ac.createGain();
    g.gain.value = gain;
    s.connect(g).connect(out);
    s.start(t);
    return true;
  }

  function choke(t) {
    if (!openHat) return;
    openHat.g.gain.cancelScheduledValues(t);
    openHat.g.gain.setTargetAtTime(0.001, t, 0.012);
    openHat = null;
  }

  function snare(t, v) {
    const bright = 1500 + 2500 * v;
    osc(t, 190, 140, 0.09, 0.45 * v, "triangle");
    osc(t, 330, 250, 0.06, 0.25 * v, "triangle");
    noise(t, 0.14, "highpass", bright, 0.65 * v);
    noise(t + 0.004, 0.28, "bandpass", 4200, 0.35 * v, 1.2); // the wires' buzz, ringing after the crack
  }

  function hat(t, v, open) {
    choke(t);
    if (open) openHat = noise(t, 0.6, "highpass", 7000, 0.45 * v);
    else noise(t, 0.05, "highpass", 8000, 0.5 * v);
  }

  // p: the pad ({t: "kick" | "snare" | "hat" | "crash" | "ride" | "tom", f}); v: hit speed 0..1.
  function play(p, v = 1) {
    if (muted) return;
    context();
    const t = ac.currentTime, g = level(v);
    if (p.t !== "hat" && sample(p.t, t, g)) return;
    if (p.t === "hat") {
      if (sample(hatOpen ? "hat-open" : "hat-closed", t, g)) return choke(t);
      return hat(t, g, hatOpen);
    }
    if (p.t === "kick") return osc(t, 150, 45, 0.35, 1.0 * g);
    if (p.t === "snare") return snare(t, g);
    if (p.t === "crash") return noise(t, 1.1, "highpass", 3000 + 2000 * v, 0.5 * g);
    if (p.t === "ride") { noise(t, 0.7, "bandpass", 6500, 0.35 * g); return osc(t, 880, 860, 0.5, 0.12 * g, "square"); }
    osc(t, p.f * 1.6, p.f, 0.3, 0.8 * g);
  }

  // The hi-hat pedal: closed while held. Closing an open, ringing hat chokes it with a "chick".
  function pedal(closed) {
    const was = hatOpen;
    hatOpen = !closed;
    if (ac && was && closed && openHat) { const t = ac.currentTime; choke(t); noise(t, 0.03, "highpass", 9000, 0.25); }
  }

  global.drumSound = {
    play, pedal, latency, context, level, output: () => { context(); return out; },
    set muted(on) { muted = !!on; }, get muted() { return muted; },
    get hatOpen() { return hatOpen; }, get samples() { return Object.keys(samples); },
  };
})(window);
