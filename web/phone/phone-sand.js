/* The phone page's startup: sand into the face, with the opening music (moved out of phone.js, #1860). */
(function () {
  "use strict";

  const P = window.ArvexPhone;
  const { $, store, STATUS, setStatus, arvexState, startListening, unlockAudio } = P;

  // ---- the startup: sand into the face, with the opening music -----------------------
  // Like the PC (web/stream.js, arvex/opening.py): a stream of sand sweeps up the screen and the face
  // forms where it lands, with the PC's chosen opening music. iOS plays sound only after a tap, so the
  // app waits for the first one; without a tap the sand plays on its own. Waking from sleep plays the
  // sand again without music, like the PC, so it doesn't cover what's said after "ARVEX".
  const INTRO_KEY = "arvex-phone-intro";
  const SAND_MS = 2600;      // the sand's trip from the bottom corner into the face
  const TAP_WAIT_MS = 6000;  // no tap by then: the sand plays without the music
  const VIRTUAL = 1100;      // stream.js sizes are desktop pixels: the phone counts as this wide
  const MUSIC_VOLUME = 0.8;
  P.introOn = store.get(INTRO_KEY) !== "off";
  P.introOnConnect = false;  // "Start ARVEX" was pressed: play the startup once ARVEX answers
  let introTimer = 0;
  let formTimer = 0;
  P.music = null;            // the opening music while it plays
  let musicBytes = null;     // Promise<ArrayBuffer|null>, fetched early so a tap plays it at once

  function fetchMusic() {
    if (!P.token) return Promise.resolve(null);
    return fetch("/api/opening", { headers: { Authorization: `Bearer ${P.token}` } })
      .then((r) => (r.status === 200 ? r.arrayBuffer() : null))  // 204: switched off at the PC
      .catch(() => null);
  }

  function holdFace(held) {
    document.body.classList.toggle("held", held);
    if (P.shown) P.shown.paused = held;  // a hidden face draws nothing, leaving the phone's GPU to the sand
  }

  // The route, in stream.js's desktop pixels: in from below the bottom left corner, across and back,
  // and into the middle of the head, where the face's swirl-in starts when sand flows in.
  function sweep() {
    const w = window.innerWidth, h = window.innerHeight;
    const k = VIRTUAL / w;
    const cx = P.shown && Number.isFinite(P.shown.cx) ? P.shown.cx : w / 2;
    const cy = P.shown && Number.isFinite(P.shown.cy) ? P.shown.cy : h * 0.42;
    const route = [[-0.2 * w, 1.08 * h], [0.85 * w, 0.82 * h], [0.15 * w, 0.62 * h], [cx, cy]]
      .map(([x, y]) => [Math.round(x * k), Math.round(y * k)]);
    const from = Date.now() + 100;
    return { route, rect: [0, 0, VIRTUAL, Math.round(h * k)], from, to: from + SAND_MS };
  }

  function playSand() {
    clearTimeout(formTimer);
    const trip = sweep();
    if (!window.ArvexSand || window.ArvexSand.play(trip) === null) {  // reduced motion: the face just forms
      holdFace(false);
      if (P.shown) P.shown.replayIntro();
      return;
    }
    holdFace(true);
    formTimer = setTimeout(() => {
      holdFace(false);
      if (P.shown) P.shown.replayIntro(true);
    }, trip.to - Date.now());
  }

  function startIntro(withMusic) {
    P.introWaiting = false;
    clearTimeout(introTimer);
    playSand();
    if (withMusic) playMusic();
    setStatus(P.linkOnline ? STATUS[arvexState()] || "Standing by" : "Reconnecting to ARVEX");
  }

  async function playMusic() {
    const bytes = await (musicBytes || fetchMusic());
    musicBytes = null;  // asked again next time: the choice may change at the PC
    if (!bytes || !P.soundOn || !P.audio || P.current) return;  // muted here, or ARVEX is already talking
    if (P.audio.state !== "running") await P.audio.resume().catch(() => {});
    let buffer;
    try {
      buffer = await new Promise((resolve, reject) => P.audio.decodeAudioData(bytes, resolve, reject));
    } catch {
      return;
    }
    if (P.current || P.audio.state !== "running") return;
    stopMusic();
    const gain = P.audio.createGain();
    gain.gain.value = MUSIC_VOLUME;
    gain.connect(P.audio.destination);  // not through the analyser: the mouth stays still
    const source = P.audio.createBufferSource();
    source.buffer = buffer;
    source.connect(gain);
    source.onended = () => { if (P.music === source) { P.music = null; startListening(); } };
    P.music = source;
    source.start();
  }

  function stopMusic() {
    if (!P.music) return;
    const old = P.music;
    P.music = null;
    old.onended = null;
    try { old.stop(); } catch { /* already over */ }
  }

  function showIntro() {
    $("intro").textContent = P.introOn ? "Intro on" : "Intro off";
    $("intro").setAttribute("aria-pressed", String(P.introOn));
  }
  showIntro();
  $("intro").addEventListener("click", () => {
    P.introOn = !P.introOn;
    store.set(INTRO_KEY, P.introOn ? "on" : "off");
    showIntro();
    if (P.introOn) {
      unlockAudio();
      startIntro(true);  // a preview, and the tap lets the music play
    } else {
      P.introWaiting = false;
      clearTimeout(introTimer);
      clearTimeout(formTimer);
      stopMusic();
      if (document.body.classList.contains("held")) { holdFace(false); if (P.shown) P.shown.replayIntro(); }
    }
  });

  // At launch: hold the face black and wait for the tap that lets the music play.
  if (P.introOn && P.token) {
    musicBytes = fetchMusic();
    P.introWaiting = true;
    holdFace(true);
    introTimer = setTimeout(() => startIntro(false), TAP_WAIT_MS);
  }

  Object.assign(P, { playSand, startIntro, stopMusic });
})();
