/* The phone page's link to ARVEX: the WebSocket, starting ARVEX from the phone, and checking the link on the way
 * back to the app (moved out of phone.js, #1860). phone.js adds revive's listeners once every part has loaded. */
(function () {
  "use strict";

  const P = window.ArvexPhone;
  const { $, TOKEN_KEY, store, setStatus, showPairing } = P;
  const UNPAIRED = 4401;  // the server's close code for a missing or forgotten token

  // ---- connection ----------------------------------------------------------------
  // iOS can leave a socket half dead after the app was closed or the phone slept: it never opens,
  // or it looks open but nothing arrives. So a socket that doesn't answer in time is dropped and
  // a new one made, and coming back to the app checks the connection straight away.
  const CONNECT_MS = 8000;   // a new socket must hear from ARVEX by then
  const PING_MS = 15000;     // how often the page checks an open socket
  const SILENT_MS = 40000;   // nothing heard for this long: the socket is dead
  const MAX_RETRY_MS = 5000;
  let ws = null;
  let retry = 1000;
  let retryTimer = 0;
  let heardAt = 0;
  P.linkOnline = false;
  // What the phone saw, for ARVEX's log (web/phone/events.js, #1099); sent only on a link ARVEX has answered.
  // Diagnostics are optional: if events.js didn't load (cached shell, ARVEX closed) the page still starts.
  const events = typeof ArvexPhoneEvents === "undefined"
    ? { record() {}, flush() { return true; }, clear() {}, size: () => 0 }
    : ArvexPhoneEvents.create({ send: (msg) => P.linkOnline && send(msg), now: () => Date.now() });
  let droppedAt = 0;  // when the link went, for ws_reconnect
  let dropCode = null;
  function linkLost(code) {  // call before setLink(false)
    if (droppedAt || !P.linkOnline) return;  // only a link that was up; the retries after it are the same outage
    droppedAt = Date.now();
    dropCode = Number.isInteger(code) ? code : null;
  }

  function connect() {
    clearTimeout(retryTimer);
    if (!P.token) { showPairing(); return; }
    if (ws) return;
    const proto = location.protocol === "https:" ? "wss" : "ws";
    const socket = new WebSocket(`${proto}://${location.host}/api/ws`);
    ws = socket;
    socket.onopen = () => socket.send(JSON.stringify({ type: "hello", token: P.token }));
    socket.onclose = (event) => {
      if (ws !== socket) return;
      ws = null;
      if (event.code !== UNPAIRED) linkLost(event.code);
      setLink(false);
      P.stopAudio("socket-drop");
      if (event.code === UNPAIRED) {
        events.clear();  // events never outlive the pairing
        droppedAt = 0;
        P.token = null;
        store.remove(TOKEN_KEY);
        showPairing("This phone isn't paired any more. Ask ARVEX for a new code.");
        return;
      }
      retryLater();
    };
    socket.onmessage = (event) => {
      if (ws !== socket) return;
      let msg;
      try { msg = JSON.parse(event.data); } catch { return; }
      heardAt = Date.now();
      retry = 1000;
      const back = !P.linkOnline;
      setLink(true);
      if (back) {
        if (droppedAt) {
          events.record("ws_reconnect", { code: dropCode, offline_s: (Date.now() - droppedAt) / 1000 });
          droppedAt = 0;
        }
        events.flush();
      }
      if (msg.type !== "pong") P.handle(msg);
    };
    setTimeout(() => { if (ws === socket && !P.linkOnline) restart(); }, CONNECT_MS);
  }

  function retryLater() {
    clearTimeout(retryTimer);
    retryTimer = setTimeout(connect, retry);
    retry = Math.min(retry * 2, MAX_RETRY_MS);
  }

  // Let go of the current socket, whatever state it's in, and make a new one.
  function restart() {
    const old = ws;
    ws = null;
    if (old) {
      old.onclose = old.onmessage = null;
      try { old.close(); } catch { /* already closed */ }
    }
    linkLost(null);  // a dead socket has no close code
    setLink(false);
    P.stopAudio("socket-drop");
    retryLater();
  }

  function send(msg) {
    if (ws && ws.readyState === WebSocket.OPEN) { ws.send(JSON.stringify(msg)); return true; }
    return false;
  }

  function setLink(online) {
    P.linkOnline = online;
    $("link").classList.toggle("online", online);
    $("link-label").textContent = online ? "Online" : "Offline";
    if (!online) setStatus("Reconnecting to ARVEX");
    arvexStarting.setOnline(online);
  }

  // ---- starting ARVEX from the phone -----------------------------------------------
  // When ARVEX is closed, the PC's always-on starter (arvex/starter.py, reached at /starter) can open
  // it. web/phone/starting.js asks it whether ARVEX is already on its way, and shows the button or
  // "ARVEX is starting…".
  const arvexStarting = ArvexStarting.create({
    byId: $, fetch: (...args) => fetch(...args), getToken: () => P.token, now: () => Date.now(),
    setTimeout: (fn, ms) => setTimeout(fn, ms), clearTimeout: (id) => clearTimeout(id),
    makeAbort: () => (typeof AbortController === "function" ? new AbortController() : null),
  });

  $("start").addEventListener("click", async () => {
    P.unlockAudio();
    const button = $("start");
    button.disabled = true;
    let note = "Can't reach the starter on the PC. Is the PC on, with Tailscale running?";
    let calm = false;
    try {
      // "/starter" is the path scripts/install-starter.bat gives the starter in `tailscale serve`.
      const response = await fetch("/starter/api/start", { method: "POST", headers: { Authorization: `Bearer ${P.token}` } });
      const body = await response.json().catch(() => ({}));
      if (response.ok && body.ok) {
        calm = true;
        note = body.running ? "ARVEX is already running. Reconnecting..." : "Starting ARVEX on the PC. It takes about half a minute.";
        if (!body.running) {
          P.introOnConnect = P.introOn;  // the startup plays as ARVEX comes up
          arvexStarting.started();
        }
        retry = 1000;
        if (!ws) connect();
      } else if (response.status === 401) {
        note = "This phone isn't paired any more. Pair it again at the PC.";
      } else if (body.error) {
        note = body.error;
      }
    } catch { /* the PC or the starter isn't there */ }
    P.showError(note, calm);
    setTimeout(() => { button.disabled = false; }, 10000);
  });

  setInterval(() => {
    if (!ws || ws.readyState !== WebSocket.OPEN) return;
    if (P.linkOnline && Date.now() - heardAt > SILENT_MS) { restart(); return; }
    send({ type: "ping" });
  }, PING_MS);

  // Coming back to the app (reopening it, unlocking the phone, Wi-Fi back) checks the link at once.
  function revive() {
    if (document.visibilityState !== "visible") return;
    retry = 1000;
    if (ws && ws.readyState === WebSocket.OPEN) {
      const askedAt = Date.now();
      send({ type: "ping" });
      setTimeout(() => { if (heardAt < askedAt) restart(); }, 4000);
    } else if (!ws) {
      connect();
    }
    P.startListening();
  }

  Object.assign(P, { events, connect, send, revive });
})();
