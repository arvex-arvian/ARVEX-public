/* The status line, the "Go ahead" caption and the `state` message, for app.js (moved out of app.js, #1780). */
(function () {
"use strict";

function create({ $, params, face, useDesign, setPaused, notesSign, enrol, confirmCard, listCard, showCall, setStatus,
                  waitForSand, SAND_WAIT_MS }) {
  const STATUS = {
    idle: "Standing by",
    listening: "Listening",
    thinking: "Thinking",
    speaking: "Speaking",
    notes: "Taking notes",
    sleeping: "Sleeping",
  };

  // ---- captions -------------------------------------------------------------
  // A big centred "Go ahead" when ARVEX starts listening. (Dilshan didn't want the reel's
  // "Opening humanoid view" line at launch or on waking, so there is none.)
  const caption = $("caption");
  const { setText } = window.ArvexScriptLang;  // lang="si" on Sinhala text (#75)
  const CAPTION = {
    goMs: 3500,           // how long "Go ahead" stays if the user says nothing
    talkLevel: 0.3,       // mic level that counts as the user talking, which hides "Go ahead"
  };
  let captionTimers = [];
  let captionKind = "";

  function hideCaption() {
    captionTimers.forEach(clearTimeout);
    captionTimers = [];
    caption.classList.remove("show");
    captionKind = "";
  }

  function showCaption(kind, text, holdMs) {
    hideCaption();
    captionKind = kind;
    caption.className = `caption ${kind}`;
    const later = (fn, ms) => captionTimers.push(setTimeout(fn, ms));
    setText(caption, text);
    requestAnimationFrame(() => caption.classList.add("show"));
    later(hideCaption, holdMs);
  }

  // ---- the `state` message (from handle() in app.js) ----
  let build = null;  // the ARVEX run this page first connected to
  function onState(msg) {
    if (msg.build) {
      // ARVEX restarted, maybe after an update: reload so this tab runs the new face.
      if (build !== null && msg.build !== build) { location.reload(); return; }
      build = msg.build;
    }
    // The backend's ARVEX_FACE, unless this page was opened with ?face= or switched with V.
    if (msg.face && !params.has("face")) useDesign(msg.face, false);
    if ("paused" in msg) setPaused(!!msg.paused);
    if (msg.notes) notesSign.set(msg.notes);  // the first message a new face gets, so a reload shows the sign at once
    if (msg.enrol) enrol.apply(msg.enrol, true);  // likewise a reload goes back to the step it was on
    if (msg.call && !confirmCard.isOpen()) showCall(msg.call);  // a reload mid-call gets the card back
    const wasListening = document.body.dataset.state === "listening";
    const wasSleeping = document.body.dataset.state === "sleeping";
    document.body.dataset.state = msg.state;
    face.setState(msg.state);  // designs have no sleeping look of their own: CSS dims the canvas instead
    if (msg.state === "sleeping") {
      hideCaption();
      setText($("user-line"), "");
      setText($("arvex-line"), "");
    } else if (wasSleeping && msg.detail === "waking-sand") {
      waitForSand(SAND_WAIT_MS, false);  // the sand's own message says when it reaches the face
    } else if (wasSleeping) {
      // Waking up: the face forms again, like at launch.
      face.replayIntro();
    }
    if (msg.confirm) confirmCard.restore(msg.confirm, msg.state);  // a reload mid-question gets the card back
    confirmCard.onState(msg.state, msg.detail);
    listCard.onState(msg.state, msg.detail);
    let label = STATUS[msg.state] || msg.state;
    if (msg.state === "listening" && confirmCard.isOpen()) label = "Awaiting your answer";
    if (msg.state === "listening" && msg.detail === "follow-up") label = "Listening (go ahead)";
    if (msg.state === "notes" && msg.detail === "paused") label = "Notes paused";
    if (msg.state === "thinking" && msg.detail === "transcribing") label = "Processing";
    setStatus(enrol.isOpen() ? enrol.statusLabel(label) : label);
    enrol.onState(msg.state);
    if (msg.state === "listening") {
      face.setMicLevel(0);
      // Once per turn: a repeated listening message must not bring it back while the user talks.
      // Never while a card is open: "Go ahead" under a pending approval could read as approved.
      if (!wasListening && !confirmCard.isOpen()) showCaption("go", "Go ahead", CAPTION.goMs);
    } else if (captionKind === "go") {
      hideCaption();
    }
  }

  function onLevel(msg) {
    if (captionKind === "go" && msg.value > CAPTION.talkLevel) hideCaption();  // the user started talking
  }

  return { onState, onLevel, hideCaption };
}

(window.ArvexApp = window.ArvexApp || {}).state = { create };
})();
