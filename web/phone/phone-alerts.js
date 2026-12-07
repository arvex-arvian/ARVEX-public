/* The phone page's service worker and its alerts, Web Push (moved out of phone.js, #1860). */
(function () {
  "use strict";

  const P = window.ArvexPhone;
  const { $, showError } = P;

  // A copy of the app's own files, so it still opens (and can start ARVEX) while ARVEX is closed.
  if ("serviceWorker" in navigator && window.isSecureContext) {
    navigator.serviceWorker.register("/sw.js").catch(() => { /* the app still works, just not while ARVEX is closed */ });
  }

  // ---- alerts: Web Push (#112) -------------------------------------------------------
  // Only the Home Screen app on iOS 16.4+ can get pushes. Permission is asked on the tap, never before.
  // The PC sends generic pushes ("ARVEX has an update"); the real text stays on the PC.
  const authed = (extra) => ({ Authorization: `Bearer ${P.token}`, ...extra });
  const standalone = navigator.standalone === true || window.matchMedia("(display-mode: standalone)").matches;
  const pushReady = standalone && "serviceWorker" in navigator && "PushManager" in window && "Notification" in window;

  function showAlerts(on) {
    $("alerts").textContent = on ? "Alerts on" : "Alerts off";
    $("alerts").setAttribute("aria-pressed", String(on));
  }

  function keyBytes(text) {
    const raw = atob(text.replace(/-/g, "+").replace(/_/g, "/").padEnd(Math.ceil(text.length / 4) * 4, "="));
    return Uint8Array.from(raw, (ch) => ch.charCodeAt(0));
  }

  async function turnAlerts(on) {
    const registration = await navigator.serviceWorker.ready;
    let sub = await registration.pushManager.getSubscription();
    if (!on) {
      if (sub) await sub.unsubscribe();
      await fetch("/api/push/subscribe", { method: "DELETE", headers: authed() });
      return;
    }
    if ((await Notification.requestPermission()) !== "granted") throw new Error("denied");
    if (!sub) {
      const reply = await fetch("/api/push/key", { headers: authed() });
      const body = await reply.json();
      if (!reply.ok || !body.key) throw new Error("no key");
      sub = await registration.pushManager.subscribe({ userVisibleOnly: true, applicationServerKey: keyBytes(body.key) });
    }
    const reply = await fetch("/api/push/subscribe", {
      method: "POST", headers: authed({ "Content-Type": "application/json" }), body: JSON.stringify(sub.toJSON()),
    });
    if (!reply.ok) throw new Error("rejected");
  }

  async function startAlerts() {
    if (!P.token) return;
    if (!pushReady) { $("alerts-note").hidden = false; return; }
    $("alerts").hidden = false;
    let on = false;
    try {
      const registration = await navigator.serviceWorker.ready;
      on = Notification.permission === "granted" && (await registration.pushManager.getSubscription()) !== null;
    } catch { /* shown as off */ }
    showAlerts(on);
    $("alerts").addEventListener("click", async () => {
      const want = $("alerts").getAttribute("aria-pressed") !== "true";
      $("alerts").disabled = true;
      try {
        await turnAlerts(want);
        showAlerts(want);
      } catch {
        showAlerts(!want);
        showError(want ? "Couldn't turn on alerts. Allow notifications for ARVEX in Settings." : "Couldn't turn off alerts.");
      }
      $("alerts").disabled = false;
    });
  }
  startAlerts();
})();
