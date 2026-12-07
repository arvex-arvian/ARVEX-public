/* Messages from the backend, for app.js (moved out of app.js, #1780). The `state` message is web/app-state.js. */
(function () {
"use strict";

function create({ $, face, theme, setPaused, notesSign, enrol, confirmCard, listCard, callCard, gatePanel, layout, showCall,
                  tvBoard, onState, onLevel, hideCaption, sandArrives, setTimers, setCaptions, setClockPinned,
                  setMemoryPanel, enqueueAudio, stopAudio, showError }) {
  let lastUser = "";
  const { setText } = window.ArvexScriptLang;  // the lines get lang="si" when they hold Sinhala (#75)
  function handle(msg) {
    switch (msg.type) {
      case "state":
        onState(msg);
        break;
      case "list":  // a list ARVEX read out, or {hide: true}; never shown while a confirm card is open
        if (msg.hide === true) listCard.hide();
        else if (!callCard.isOpen() && !confirmCard.isOpen()) listCard.show(msg);  // the spoken reply still covers it
        break;
      case "call":  // the whole call card, or {hide: true}; the face still shows listening and speaking under it
        if (msg.hide === true) callCard.hide();
        else if (!confirmCard.isOpen()) showCall(msg);
        break;
      case "notes":
        notesSign.set(msg);
        break;
      case "enrol":
        enrol.apply(msg, false);
        break;
      case "confirm":
        confirmCard.show(msg);
        hideCaption();
        break;
      case "confirm_done":
        confirmCard.done(msg);
        break;
      case "action":
        confirmCard.onAction(msg);
        break;
      case "job":
        confirmCard.onJob(msg);
        tvBoard.handle(msg);  // the TV's job rows (#84)
        break;
      case "alert":  // a card on the TV, or {id} taken down; never a state change (web/tv-board.js, #84)
      case "alert_dismiss":
        tvBoard.handle(msg);
        break;
      case "sand":
        sandArrives(msg);
        break;
      case "face":
        // ARVEX was asked to change its face: "next", or a design's name.
        if (msg.face === "next") face.next();
        else face.use(msg.face);
        break;
      case "theme":  // a screen-look theme's palette, or null for the normal colours (#1239, arvex/themes.py)
        theme.apply(msg.palette);
        break;
      case "timer":
        if (Array.isArray(msg.items)) setTimers(msg.items);
        break;
      case "layout":  // "TV mode" / "desk layout" for this session, or ARVEX_FACE_LAYOUT when a face connects
        layout.apply(msg);
        break;
      case "handover":  // ARVEX is about to use or is using the real mouse and keyboard (#1037)
        if (window.handoverCard) window.handoverCard.show(msg);
        break;
      case "brain":  // which brain answered, and offline (#40): web/brain-badge.js
        if (window.brainBadge) window.brainBadge.show(msg);
        break;
      case "captions":  // "hide captions" / "show captions", saved by ARVEX
        setCaptions(!!msg.on);
        break;
      case "window_moved":  // a window changed screens: the face draws a particle trail
        face.windowMoved(msg);
        break;
      case "window_trails":  // "turn window trails off" / "on", saved by ARVEX
        face.trails = !!msg.on;
        break;
      case "clock":  // "pin the clock" / "hide the clock", saved by ARVEX
        setClockPinned(!!msg.on);
        break;
      case "panel":
        if (msg.name === "memory") setMemoryPanel(!!msg.open, false, msg.view === "log" ? "log" : "facts");
        if (msg.name === "gate" && msg.open === true) {
          setMemoryPanel(false, false);
          gatePanel.show();
        } else if (msg.name === "gate") {
          gatePanel.hide(false);
        }
        break;
      case "voices_ignored":  // only shown while the gate panel is open
        gatePanel.update(msg);
        break;
      case "level":
        face.setMicLevel(msg.value);
        enrol.onLevel(msg.value);
        onLevel(msg);
        break;
      case "transcript":
        if (msg.role === "user") {
          lastUser = msg.text;
          setText($("user-line"), msg.text);
          setText($("arvex-line"), "");
        } else if (msg.role === "assistant") {
          setText($("arvex-line"), msg.text);
        } else {
          setText($("user-line"), "");
          setText($("arvex-line"), msg.text);
        }
        break;
      case "speak":
        enqueueAudio(msg);
        break;
      case "stop_audio":
        stopAudio();
        break;
      case "paused":
        setPaused(!!msg.paused);
        break;
      case "wall":  // the wall touchscreen's calibration screen (web/wall-card.js, #2166)
        if (window.ArvexWallCard) window.ArvexWallCard.show(msg);
        break;
      case "capture":
        flashCapture(msg.source);
        break;
      case "error":
        showError(msg.message);
        break;
    }
  }

  // A screenshot or webcam photo was just sent to Claude: say which, for about a second. An unknown source
  // counts as the screen. Only the label is shown, never the picture.
  const CAPTURE_FLASH_MS = 1200;
  let captureTimer = 0;
  function flashCapture(source) {
    const el = $("capture-flash");
    const camera = source === "camera";
    el.dataset.source = camera ? "camera" : "screen";
    el.textContent = camera ? "Looking through your camera" : "Looking at your screen";
    el.hidden = true; void el.offsetWidth; // restart the animation
    el.hidden = false;
    clearTimeout(captureTimer);
    captureTimer = setTimeout(() => { el.hidden = true; }, CAPTURE_FLASH_MS);
  }

  return { handle, lastUser: () => lastUser };
}

(window.ArvexApp = window.ArvexApp || {}).messages = { create };
})();
