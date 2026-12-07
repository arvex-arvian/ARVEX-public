/* Hands-free on the phone (#1970): the switch, the screen kept on, the listening dot and the follow-up.
 * phone-mic.js, before this, hears and sends each sentence; this decides when it listens and shows it. */
(function () {
  "use strict";

  const P = window.ArvexPhone;
  const { $, store, STATUS, setStatus, events } = P;
  const LISTEN_KEY = "arvex-phone-listen";
  const REPLY_WAIT_MS = 120000;  // a reply that never comes doesn't leave a follow-up waiting forever
  const NOTE = "Works only while ARVEX is open on screen. Locking the phone or switching apps stops the mic.";
  const NO_LOCK = "Set Auto-Lock to Never while using hands-free.";
  const chip = $("listen");
  const note = $("listen-note");
  P.handsFree = store.get(LISTEN_KEY) !== "off";  // on unless switched off on this phone, as before #1970
  P.followUpMs = 6000;           // ARVEX_FOLLOW_UP_SECONDS, sent by the PC with its state
  P.followUp = "";               // "sent", then "replying": a request from this phone whose reply isn't over
  P.followUpAt = 0;
  if (!(navigator.mediaDevices && navigator.mediaDevices.getUserMedia)) chip.hidden = true;  // needs the https address

  function showChip() {
    chip.textContent = P.handsFree ? "Hands-free on" : "Hands-free off";
    chip.setAttribute("aria-pressed", String(P.handsFree));
    note.hidden = !P.handsFree;
  }
  showChip();

  function setHandsFree(on) {
    P.handsFree = on;
    store.set(LISTEN_KEY, on ? "on" : "off");
    if (on) { holdScreen(); P.startListening(); } else {
      P.followUp = "";
      releaseScreen();
      if (!P.isDirect()) { P.stopListening(); P.needsTap = false; }
    }
    showChip();
    if (P.linkOnline) setStatus(STATUS[P.arvexState()] || "Standing by");
    showHandsFree();
  }
  chip.addEventListener("click", () => setHandsFree(!P.handsFree));
  // H on a hardware keyboard, the same as the chip, except while typing or choosing, and once per press.
  document.addEventListener("keydown", (e) => {
    if ((e.key === "h" || e.key === "H") && !e.metaKey && !e.ctrlKey && !e.altKey && !e.repeat
        && !(e.target && e.target.closest && e.target.closest("input, textarea, select, [contenteditable]"))) {
      setHandsFree(!P.handsFree);
    }
  });

  // ---- the screen stays on while hands-free is on (Screen Wake Lock) ---------------------
  // iOS stops the mic when the screen locks, so a dark screen would end hands-free. The lock is let go
  // when the page is hidden (iOS drops it anyway) and taken again on the way back.
  let wakeLock = null;
  let asking = null;             // one request at a time, however many events ask
  let lockFailed = false;        // logged once a page load
  function holdScreen() {
    if (!P.handsFree || wakeLock || asking || document.visibilityState !== "visible") return asking;
    if (!(navigator.wakeLock && navigator.wakeLock.request)) { lockRefused("unsupported"); return null; }
    asking = navigator.wakeLock.request("screen").then((lock) => {
      if (!P.handsFree || document.visibilityState !== "visible") { lock.release().catch(() => {}); return; }
      wakeLock = lock;
      lock.addEventListener("release", () => { if (wakeLock === lock) wakeLock = null; });
      note.textContent = NOTE;
      note.classList.remove("warn");
    }, (err) => lockRefused(err && typeof err.name === "string" ? err.name : "unknown"))
      .finally(() => { asking = null; });
    return asking;
  }
  // Low Power Mode, or a home screen app on an iOS that refuses it: hands-free still works while the screen is on.
  function lockRefused(reason) {
    note.textContent = NO_LOCK;
    note.classList.add("warn");
    if (!lockFailed) events.record("wake_lock_failed", { reason });
    lockFailed = true;
  }
  function releaseScreen() {
    const lock = wakeLock;
    wakeLock = null;
    if (lock) lock.release().catch(() => {});
  }
  document.addEventListener("visibilitychange", () => {
    if (document.visibilityState === "visible") holdScreen(); else {
      releaseScreen();
      P.followUp = "";  // the reply plays on while hidden: no wake-free window when the page comes back
      if (P.directKind === "follow") P.endDirect();
    }
    showHandsFree();
  });

  // ---- the follow-up: after a reply to this phone, the next sentence needs no "ARVEX" -----------
  // Called by phone-mic.js once the mic may hear again (the reply and its echo over). The PC's state moved
  // "sent" to "replying" (phone-messages.js), so this phone's request has had its answer.
  function replyHeard() {
    if (P.followUp && Date.now() - P.followUpAt > REPLY_WAIT_MS) P.followUp = "";
    if (P.followUp !== "replying") return;
    P.followUp = "";
    if (!P.handsFree || P.followUpMs <= 0 || P.isDirect()) return;
    P.beginDirect(P.followUpMs, "follow");
  }

  // ---- the listening dot: body[data-hf] for phone.css -------------------------------------------
  // off: hands-free off. wake: waiting for "ARVEX". follow: just talk (a follow-up, or after Talk or "ARVEX").
  // busy: ARVEX is thinking or speaking, the mic is muted. suspended: the mic is closed until a tap.
  function mode() {
    if (!P.handsFree && !P.isDirect()) return "off";
    if (!P.micLive() || P.needsTap || document.visibilityState !== "visible") return "suspended";
    if (!P.canHear()) return "busy";
    return P.isDirect() ? "follow" : "wake";
  }
  let shownLevel = -1;
  function showHandsFree(rms = 0) {
    const now = mode();
    if (document.body.dataset.hf !== now) {
      // The line under the status runs out with the window: the follow-up's, or the 8 s after Talk.
      if (now === "follow") document.body.style.setProperty("--hf-window", `${Math.max(0, P.directUntil - Date.now()) / 1000}s`);
      document.body.dataset.hf = now;
    }
    const level = Math.round(Math.min(1, rms * 8) * 20) / 20;
    if (level !== shownLevel) document.body.style.setProperty("--hf-level", String(level));
    shownLevel = level;
  }

  showHandsFree();
  holdScreen();
  Object.assign(P, { setHandsFree, showHandsFree, replyHeard, holdScreen });
})();
