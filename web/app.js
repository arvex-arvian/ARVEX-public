/* ARVEX face controller: talks to the Python backend and plays ARVEX's voice. */
(function () {
  "use strict";

  const $ = (id) => document.getElementById(id);
  const params = new URLSearchParams(location.search);
  const demoMode = ["demo", "state", "confirm", "card", "alerts"].some((name) => params.has(name));

  // ---- face design (web/app-face.js) -------------------------------------------
  const { face, layout, useDesign, shown } = window.ArvexApp.face.create({ $, params, send });
  const theme = window.ArvexApp.theme.create({ body: document.body, face });  // screen-look themes (#1239)

  // ---- timers and alarms (#92, web/app-timers.js) ------------------------------
  const timers = window.ArvexApp.timers.create({ $ });

  // ?at= and waking: the face waits for the sand (web/app-sand.js).
  const { waitForSand, sandArrives, SAND_WAIT_MS } = window.ArvexApp.sand.create({ params, face });

  // ---- connection -------------------------------------------------------
  let ws = null;
  let retry = 500;
  const notesSign = window.ArvexNotesSign.create($("notes-sign"));  // follows only `notes` messages, never `state`

  // The list card (web/list-card.js). The confirm card always wins, so opening that one clears this one.
  const listCard = window.ArvexListCard.create({
    doc: document,
    portrait: () => window.matchMedia("(max-aspect-ratio: 3/4)").matches,
  });

  // The call card (web/call-card.js, #1358) shares the list card's slot: confirm > call > list.
  const callCard = window.ArvexCallCard.create({
    doc: document,
    portrait: () => window.matchMedia("(max-aspect-ratio: 3/4)").matches,
    send,
  });

  // The voice gate panel (web/gate-panel.js, #898). It shares the memory page's spot, so opening one closes the other.
  const gatePanel = window.ArvexGatePanel.create({
    doc: document,
    onClose: () => send({ type: "panel", name: "gate", open: false }),  // so "close that" knows where things stand
  });

  // The "Shall I go ahead?" card and the action strip (web/confirm-card.js). The card sits over whichever design is on.
  const confirmCard = window.ArvexConfirmCard.create({
    doc: document,
    send,
    setConfirming(on) {
      document.body.classList.toggle("confirming", on);
      if (on) { listCard.hide(true); callCard.hide(true); }  // the hub keeps the call; its next message brings it back
      face.setConfirming(on);
    },
    reducedMotion: () => window.matchMedia("(prefers-reduced-motion: reduce)").matches,
  });

  const enrol = window.ArvexEnrol.create({ $, send, showError });  // the "learn my voice" card (web/enrol.js)
  const tvBoard = window.ArvexTvBoard.create({ doc: document, send });  // the TV's alert cards and job rows (#84)

  function setCaptions(on) {
    document.body.dataset.captions = on ? "on" : "off";
  }

  function setClockPinned(on) {  // pinned: the clock stays while the rest of the HUD fades
    document.body.dataset.clock = on ? "on" : "off";
  }

  function connect() {
    const proto = location.protocol === "https:" ? "wss" : "ws";
    ws = new WebSocket(`${proto}://${location.host}/ws`);
    ws.onopen = () => {
      retry = 500;
      setLink(true);
      if (face.design) send({ type: "face_shown", face: face.design });
    };
    ws.onclose = () => {
      setLink(false);
      stopAudio();
      notesSign.set(null);  // offline it can't know; the next hello brings it back
      listCard.hide(true);
      callCard.hide(true);  // its HANG UP can't reach ARVEX now; the next hello brings the card back
      confirmCard.reset();  // nothing can answer it now, and a stale card would look like a pending approval
      enrol.close();  // likewise: the backend closes the session when the last face leaves
      tvBoard.reset();  // nothing can dismiss an alert card now: they collapse into "Last alert"
      setTimeout(connect, retry);
      retry = Math.min(retry * 2, 5000); // keep under FACE_RECONNECT_SECONDS in arvex/main.py
    };
    ws.onmessage = (event) => {
      let msg;
      try { msg = JSON.parse(event.data); } catch { return; }
      handle(msg);
    };
  }

  function send(msg) {
    if (ws && ws.readyState === WebSocket.OPEN) ws.send(JSON.stringify(msg));
  }

  function setLink(online) {
    $("link").classList.toggle("online", online);
    $("link-label").textContent = online ? "Online" : "Offline";
    // Keep the HUD showing while offline, so a deaf ARVEX never looks like a calm idle face.
    document.body.classList.toggle("hud-pinned", !online);
    if (!online) setStatus("Reconnecting to ARVEX");
  }

  function setStatus(text) {
    $("status").textContent = text;
  }

  function showCall(msg) {
    if (callCard.show(msg)) listCard.hide(true);  // one slot: the call card wins over a list
  }

  // The kill switch: the Stop button turns into a "Paused" indicator while tools are paused.
  let paused = false;
  function setPaused(value) {
    paused = value;
    document.body.classList.toggle("paused", paused);
    const button = $("stop");
    button.textContent = paused ? "Paused" : "Stop";
    button.setAttribute("aria-pressed", String(paused));
  }
  $("stop").addEventListener("click", (e) => {
    e.stopPropagation();
    stopAudio();
    send({ type: paused ? "resume" : "stop_all" });
  });

  // ---- memory page (web/app-memory.js) -------------------------------------------
  const { setMemoryPanel, memoryPanel } = window.ArvexApp.memory.create({ $, send, showError, gatePanel });

  let errorTimer = null;
  function showError(text) {
    const el = $("error");
    el.textContent = text;
    el.hidden = false;
    clearTimeout(errorTimer);
    errorTimer = setTimeout(() => { el.hidden = true; }, 7000);
  }

  // ---- audio (web/app-audio.js) ---------------------------------------------------
  const { enqueueAudio, stopAudio, unlockAudio } = window.ArvexApp.audio.create({ $, send, face, demoMode });

  // ---- messages from the backend (web/app-state.js, web/app-messages.js) ----------
  const { onState, onLevel, hideCaption } = window.ArvexApp.state.create({
    $, params, face, useDesign, setPaused, notesSign, enrol, confirmCard, listCard, showCall, setStatus,
    waitForSand, SAND_WAIT_MS });
  const { handle, lastUser } = window.ArvexApp.messages.create({
    $, face, theme, setPaused, notesSign, enrol, confirmCard, listCard, callCard, gatePanel, layout, showCall, tvBoard,
    onState, onLevel, hideCaption, sandArrives, setTimers: timers.set, setCaptions, setClockPinned,
    setMemoryPanel, enqueueAudio, stopAudio, showError });

  // ---- frame rate (web/app-fps.js) and input (web/app-keys.js) --------------------
  const { fpsMeter, startFps } = window.ArvexApp.fps.create({ params, send, face, shown });
  window.ArvexApp.keys.create({
    $, send, face, layout, enrol, memoryPanel, setMemoryPanel, callCard, confirmCard, listCard, gatePanel, tvBoard,
    unlockAudio, stopAudio, setCaptions, setClockPinned, timers, fpsMeter, startFps });

  // ---- HUD ------------------------------------------------------------------------
  // The reference shows only the figure and its small status label, so the title,
  // clock, status line and key hints stay hidden until the mouse moves or a key is
  // pressed, then fade out again. They also show for a moment on load, so the keys can
  // be found, and stay up while ARVEX is offline. Screen readers still hear the status line.
  let hudTimer = 0;
  const wakeHud = () => {
    document.body.classList.add("hud-awake");
    clearTimeout(hudTimer);
    hudTimer = setTimeout(() => document.body.classList.remove("hud-awake"), 4000);
  };
  for (const name of ["mousemove", "keydown", "touchstart"]) document.addEventListener(name, wakeHud, { passive: true });
  wakeHud();

  // ---- clock ------------------------------------------------------------------
  // Each tick waits for the next minute boundary (plus a little), so the time is never a minute stale.
  function tick() {
    const now = new Date();
    $("clock").textContent = now.toLocaleTimeString([], { hour: "2-digit", minute: "2-digit" });
    setTimeout(tick, 60_000 - (now.getSeconds() * 1000 + now.getMilliseconds()) + 50);
  }
  tick();

  // Preview without a backend: /?demo cycles the four states, /?state=thinking holds one, &theme= recolours it.
  if (demoMode) {
    window.ArvexApp.demo.create({ params, handle, face, theme, listCard, setLink });
  } else {
    connect();
  }
  window.arvex = { send, face, get lastUser() { return lastUser(); } };
})();
