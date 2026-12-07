/* ARVEX on the iPhone: the last of the page's parts (web/phone/phone-*.js, split out of this file for #1860).
 * It adds the page-wide listeners that call into several parts, now that every part has loaded, and starts
 * the page: the link, the status line and the mic. */
(function () {
  "use strict";

  const P = window.ArvexPhone;
  const { $, setStatus, events, connect, revive, dashboard, unlockAudio, startIntro, startListening } = P;

  document.addEventListener("visibilitychange", revive);
  // Its own listener: revive also runs on pageshow, online and focus, which aren't a change of page.
  document.addEventListener("visibilitychange", () => {
    events.record(document.visibilityState === "visible" ? "page_visible" : "page_hidden");
  });
  window.addEventListener("pageshow", revive);
  window.addEventListener("online", revive);
  window.addEventListener("focus", revive);
  document.addEventListener("visibilitychange", () => dashboard.visibilityChanged());

  // iOS lets sound and the mic start only inside a tap, so the first tap after opening starts them.
  document.addEventListener("touchend", () => {
    unlockAudio();
    if (P.introWaiting) startIntro(true);
    startListening();
  }, { passive: true });

  connect();
  setStatus($("status").textContent);
  startListening();
})();
