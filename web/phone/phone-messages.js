/* The phone page's side of ARVEX's messages: the paused tools, the error line and what each message does
 * (moved out of phone.js, #1860). */
(function () {
  "use strict";

  const P = window.ArvexPhone;
  const { $, useDesign, face, STATUS, setStatus, setToolbars } = P;

  // ---- messages from ARVEX -------------------------------------------------------
  P.paused = false;
  function setPaused(value) {
    P.paused = value;
    document.body.classList.toggle("paused", P.paused);
    $("stop").textContent = P.paused ? "Paused" : "Stop";
    $("stop").setAttribute("aria-pressed", String(P.paused));
    P.dashboard.setPaused(P.paused);
    P.quick.setPaused(P.paused);
  }

  let errorTimer = 0;
  function showError(text, calm = false) {
    const el = $("error");
    el.textContent = text;
    el.classList.toggle("calm", calm);
    el.hidden = false;
    clearTimeout(errorTimer);
    errorTimer = setTimeout(() => { el.hidden = true; }, 7000);
  }

  function handle(msg) {
    switch (msg.type) {
      case "toolbars":
        setToolbars(!!msg.open);
        break;
      case "quick":
        P.quick.toggle(!!msg.open);
        break;
      case "confirm":
        P.approvals.show(msg);  // the card: the action, a countdown, Deny, and Face ID when the PC offers it (#14)
        P.quick.confirm(msg);  // only a Claude Code job sent from this panel shows the countdown
        break;
      case "confirm_done":
        P.approvals.close(msg.id);
        P.quick.confirmDone();
        break;
      case "passkey_setup":
        P.approvals.offerSetup(msg);
        break;
      case "state":
        if (msg.face) useDesign(msg.face);
        if ("paused" in msg) setPaused(!!msg.paused);
        if (Number.isFinite(msg.follow_up)) P.followUpMs = Math.max(0, msg.follow_up) * 1000;  // #1970
        if (document.body.dataset.state === "sleeping" && msg.state !== "sleeping" && P.introOn && !P.introWaiting) {
          P.playSand();  // waking: the sand again, without music, like the PC
        }
        document.body.dataset.state = msg.state;
        // The reply to this phone's request has started; phone-handsfree.js listens for a follow-up after it.
        if (P.followUp === "sent" && (msg.state === "thinking" || msg.state === "speaking")) P.followUp = "replying";
        if (P.introOnConnect) { P.introOnConnect = false; P.startIntro(true); }
        face.setState(msg.state === "sleeping" ? "idle" : msg.state);
        if (msg.state !== "listening") face.setMicLevel(0);
        setStatus(STATUS[msg.state] || msg.state);
        break;
      case "face":
        if (msg.face === "next") face.next();
        else useDesign(msg.face);
        break;
      case "level":
        face.setMicLevel(Number(msg.value) || 0);
        break;
      case "transcript":
        if (msg.role === "user") {
          $("user-line").textContent = msg.text;
          $("arvex-line").textContent = "";
        } else {
          if (msg.role !== "assistant") $("user-line").textContent = "";
          $("arvex-line").textContent = msg.text;
        }
        break;
      case "speak":
        if (P.soundOn) P.enqueueAudio(msg);
        break;
      case "stop_audio":
        P.stopAudio("stopped");
        break;
      case "paused":
        setPaused(!!msg.paused);
        break;
      case "hands_free":  // "ARVEX, turn off hands-free": the chip, the mic and the screen lock follow (#1970)
        P.setHandsFree(!!msg.on);
        break;
      case "error":
        showError(msg.message);
        break;
    }
  }

  Object.assign(P, { showError, handle });
})();
