/* The phone page's pairing: the code form, and the device token it gets (moved out of phone.js, #1860). */
(function () {
  "use strict";

  const P = window.ArvexPhone;
  const { $, TOKEN_KEY, store } = P;

  // ---- pairing -------------------------------------------------------------------
  P.token = store.get(TOKEN_KEY);

  function showPairing(message) {
    $("pair").hidden = false;
    $("pair-error").textContent = message || "";
    setTimeout(() => $("pair-code").focus(), 50);
  }

  $("pair-form").addEventListener("submit", async (e) => {
    e.preventDefault();
    P.unlockAudio();
    const code = $("pair-code").value.trim();
    if (!code) return;
    $("pair-error").textContent = "Pairing...";
    try {
      const response = await fetch("/api/pair", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ code, name: /Android/.test(navigator.userAgent) ? "Android phone" : "iPhone" }),
      });
      const body = await response.json().catch(() => ({}));
      if (!response.ok || !body.token) {
        $("pair-error").textContent = body.error || "That code didn't work. Ask ARVEX for a new one.";
        return;
      }
      P.token = body.token;
      store.set(TOKEN_KEY, P.token);
      $("pair-code").value = "";
      $("pair").hidden = true;
      P.connect();
      P.openShortFromLink();  // paired from a "Short ready" link: show that Short now
      if (P.introOn) P.startIntro(true);  // pairing was a tap, so the music can play
    } catch {
      $("pair-error").textContent = "Can't reach ARVEX. Is the PC on, with ARVEX and Tailscale running?";
    }
  });

  P.showPairing = showPairing;
})();
