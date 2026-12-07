/* The phone page's message box and Stop, and the glue for its panels: the Dashboard, Quick actions, the confirm
 * card and a Short's preview (moved out of phone.js, #1860). phone.js adds the Dashboard's visibility listener. */
(function () {
  "use strict";

  const P = window.ArvexPhone;
  const { $, send, showError } = P;

  // ---- sending -------------------------------------------------------------------
  // On Android a typed phone action asks like the Shortcut, so it comes back as a button (phone-actions.js, #2148)
  const phoneActions = window.ArvexPhoneActions && ArvexPhoneActions.isAndroid(navigator.userAgent)
    ? ArvexPhoneActions.create({ doc: document, fetch: (...args) => fetch(...args), getToken: () => P.token, showError,
      showLines: (user, reply) => { $("user-line").textContent = user; $("arvex-line").textContent = reply; },
      unpaired: (note) => { P.token = null; P.store.remove(P.TOKEN_KEY); P.showPairing(note); } })
    : null;
  $("ask").addEventListener("submit", (e) => {
    e.preventDefault();
    P.unlockAudio();
    const input = $("ask-input");
    const text = input.value.trim();
    if (!text) return;
    if (phoneActions && phoneActions.wants(text)) {
      input.value = "";
      input.blur();
      phoneActions.ask(text).then((answered) => { if (!answered && !input.value) input.value = text; });
    } else if (send({ type: "ask", text })) {
      input.value = "";
      input.blur();  // hides the keyboard so the face shows again
    } else {
      showError("Not connected to ARVEX yet.");
    }
  });

  $("stop").addEventListener("click", () => {
    P.unlockAudio();
    P.stopAudio("stopped");
    // The phone can stop everything, but only the PC can turn tools back on.
    if (P.paused) showError("Tools are paused. Say \"resume tools\" at the PC to turn them back on.");
    else send({ type: "stop_all" });
  });

  // ---- the Dashboard (web/phone/dashboard.js): what the PC is doing, and the same stop_all ----------
  const dashboard = P.dashboard = ArvexDashboard.create({
    byId: $, createElement: (tag) => document.createElement(tag), fetch: (...args) => fetch(...args),
    getToken: () => P.token, sendStopAll: () => { P.unlockAudio(); P.stopAudio("stopped"); return send({ type: "stop_all" }); },
    isPageVisible: () => document.visibilityState === "visible", now: () => Date.now(),
    setTimeout: (fn, ms) => setTimeout(fn, ms), clearTimeout: (id) => clearTimeout(id),
  });
  $("dash-open").addEventListener("click", () => dashboard.open());
  $("dash-close").addEventListener("click", () => dashboard.close());
  $("dash-stop").addEventListener("click", () => dashboard.stop());
  $("dash-report").addEventListener("click", () => dashboard.report());  // #2167
  dashboard.setPaused(P.paused);

  // ---- Quick actions (web/phone/quick.js): the phone asks, the PC decides and asks for any yes itself ----
  const quick = P.quick = ArvexQuick.create({
    byId: $, createElement: (tag) => document.createElement(tag), fetch: (...args) => fetch(...args),
    getToken: () => P.token, now: () => Date.now(),
    setTimeout: (fn, ms) => setTimeout(fn, ms), clearTimeout: (id) => clearTimeout(id),
    setInterval: (fn, ms) => setInterval(fn, ms), clearInterval: (id) => clearInterval(id),
    createObjectURL: (blob) => URL.createObjectURL(blob), revokeObjectURL: (url) => URL.revokeObjectURL(url),
  });
  // ---- the confirm card and Face ID approvals (web/phone/approve.js, #14) ----
  P.approvals = ArvexApprove.create({
    byId: $, send, credentials: (window.PublicKeyCredential && navigator.credentials) || null,
    fetch: (...args) => fetch(...args), getToken: () => P.token,
    setInterval: (fn, ms) => setInterval(fn, ms), clearInterval: (id) => clearInterval(id),
    setTimeout: (fn, ms) => setTimeout(fn, ms), clearTimeout: (id) => clearTimeout(id),
    showError: (text, calm) => showError(text, calm),
  });
  $("quick-open").addEventListener("click", () => quick.open());
  $("quick-close").addEventListener("click", () => quick.close());
  quick.setPaused(P.paused);

  // ---- a Short's preview (web/phone/preview.js), from the "Short ready" push link #short=<id> ----
  const shortPreview = ArvexPreview.create({
    byId: $, createElement: (tag) => document.createElement(tag), fetch: (...args) => fetch(...args),
    getToken: () => P.token, setTimeout: (fn, ms) => setTimeout(fn, ms),
    createObjectURL: (blob) => URL.createObjectURL(blob), revokeObjectURL: (url) => URL.revokeObjectURL(url),
    copyText: (text) => navigator.clipboard.writeText(text),
  });
  function openShortFromLink() {
    const shortId = ArvexPreview.idFromHash(location.hash);
    if (shortId && P.token) shortPreview.open(shortId);
  }
  $("pv-close").addEventListener("click", () => {
    shortPreview.close();
    history.replaceState(null, "", location.pathname);  // so a reload opens the chat, not the Short again
  });
  window.addEventListener("hashchange", openShortFromLink);
  openShortFromLink();

  P.openShortFromLink = openShortFromLink;
})();
