/* Keyboard, the type-to-ARVEX box and clicks on the face, for app.js (moved out of app.js, #1780). */
(function () {
"use strict";

function create({ $, send, face, layout, enrol, memoryPanel, setMemoryPanel, callCard, confirmCard, listCard, gatePanel,
                  tvBoard, unlockAudio, stopAudio, setCaptions, setClockPinned, timers, fpsMeter, startFps }) {
  // ---- input ----------------------------------------------------------------
  const askForm = $("ask");
  const askInput = $("ask-input");

  function openAsk() {
    askForm.hidden = false;
    askInput.focus();
  }
  function closeAsk() {
    askForm.hidden = true;
    askInput.value = "";
    askInput.blur();
  }

  askForm.addEventListener("submit", (e) => {
    e.preventDefault();
    const text = askInput.value.trim();
    if (text) send({ type: "ask", text });
    closeAsk();
  });

  $("face").addEventListener("click", () => {
    unlockAudio();
    send({ type: "trigger" });
  });

  document.addEventListener("keydown", (e) => {
    if (enrol.isOpen()) {  // the voice card has the keyboard: Space/Enter record, R redoes, Esc cancels
      enrol.key(e);
      return;
    }
    if (!memoryPanel.hidden) {  // the memory page has the keyboard: Tab moves between buttons, Esc closes
      if (e.key === "Escape") setMemoryPanel(false, true);
      return;
    }
    if (document.activeElement === askInput) {
      if (e.key === "Escape") closeAsk();
      return;
    }
    if (e.ctrlKey || e.metaKey || e.altKey) return; // leave browser shortcuts alone
    if (callCard.ownsKey(e)) return;  // Enter or Space on a focused HANG UP presses it, nothing else
    if (confirmCard.key(e)) {  // Y / N answer an open card; Space and Esc below already count as a tap and a cancel
      e.preventDefault();
      return;
    }
    if (tvBoard.key(e)) return;  // A asks ARVEX to dismiss the newest alert card; with no card it does nothing (#84)
    unlockAudio();
    if (e.code === "Space") {
      e.preventDefault();
      send({ type: "trigger" });
    } else if (e.key === "Enter") {
      e.preventDefault();
      openAsk();
    } else if (e.key === "Escape") {
      listCard.hide();  // one press clears the screen, and still stops ARVEX below
      gatePanel.hide(true);
      stopAudio();
      send({ type: "stop" });
    } else if (e.key === "c" || e.key === "C") {
      send({ type: "reset" });
    } else if (e.key === "t" || e.key === "T") {
      const on = document.body.dataset.captions === "off";
      setCaptions(on);
      send({ type: "captions", on });  // saved, so it lasts across restarts
    } else if (e.key === "w" || e.key === "W") {
      face.trails = !face.trails;
      send({ type: "window_trails", on: face.trails });  // saved, so it lasts across restarts
    } else if (e.key === "k" || e.key === "K") {
      const on = document.body.dataset.clock !== "on";
      setClockPinned(on);
      send({ type: "clock", on });  // saved, so it lasts across restarts
    } else if (e.key === "d" || e.key === "D") {
      layout.toggle();  // at once and silently, like T; ARVEX is told so its own settings stay right
    } else if (e.key === "v" || e.key === "V") {
      face.next();
    } else if (e.key === "e" || e.key === "E") {
      send({ type: "ask", text: "next theme" });  // the same words as by voice, so ARVEX says the same line (#1239)
    } else if (e.key === "m" || e.key === "M") {
      setMemoryPanel(true, true);
    } else if (e.key === "l" || e.key === "L") {
      send({ type: "ask", text: "learn my voice" });
    } else if (e.key === "i" || e.key === "I") {  // the same words as by voice, so ARVEX says the same lines
      send({ type: "ask", text: gatePanel.isOpen() ? "hide ignored voices" : "show ignored voices" });
    } else if (e.key === "r" || e.key === "R") {
      send({ type: "ask", text: "show my speed chart" });  // the reply speed card (#788), same lines as by voice
    } else if (e.key === "g" || e.key === "G") {
      send({ type: "ask", text: "toggle the cover" });  // the listing images on the side screen (#864)
    } else if (e.key === "o" || e.key === "O") {  // the same words as by voice; Esc never hides the call card
      send({ type: "ask", text: callCard.isOpen() ? "hide the call card" : "show the call card" });
    } else if (e.key === "s" || e.key === "S") {  // the same words as by voice, so ARVEX says the same lines
      const running = timers.items().some((i) => i.kind === "stopwatch");
      send({ type: "ask", text: running ? "stop the stopwatch" : "start a stopwatch" });
    } else if (e.key === "p" || e.key === "P") {
      fpsMeter.hidden = !fpsMeter.hidden;
      if (!fpsMeter.hidden) startFps();
    } else if (e.key === "f" || e.key === "F") {
      if (document.fullscreenElement) document.exitFullscreen();
      else document.documentElement.requestFullscreen().catch(() => {});
    }
  });

  return {};
}

(window.ArvexApp = window.ArvexApp || {}).keys = { create };
})();
