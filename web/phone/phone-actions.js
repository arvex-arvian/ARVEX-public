/* Phone actions from the page on Android (#2148). On an iPhone the Siri Shortcut acts on ARVEX's phone actions
 * (#191); Android has no Shortcut, but a page may open sms:, tel:, geo: and app links itself.
 *
 * On Android, a typed ask that starts like a phone action ("text Mum…", "call…", "directions to…", "open…") goes
 * through /api/ask, like the Shortcut: a text or a call is read back and held until a "yes", and only then comes back
 * as an action. While that read-back waits, the next typed line goes the same way, so the yes or no reaches the hold.
 * Every other question stays on the socket, so it is spoken and answered in full as before. Spoken asks always take
 * the socket: only typed asks get buttons.
 *
 * The page shows one button per action. Nothing is sent and nothing is dialled without a tap on that button: sms:
 * and tel: open the phone's own Messages and Phone apps with the words or number filled in, and the person presses
 * send or call there. Kinds a link can't do (a timer, an alarm, a reminder, Do Not Disturb, an event, the camera,
 * settings) say so instead.
 *
 * `link(action)` is the one place that turns an action into an address; every value is URL-encoded, and only these
 * schemes are ever made. The actions were already cleaned on the PC (arvex/phone_actions.py).
 */
(function () {
  "use strict";

  // Apps a link can open; null means a page can't open it; anything else opens the Play Store search for it, never
  // an address from the action.
  const APPS = {
    spotify: "spotify:", youtube: "https://www.youtube.com/", whatsapp: "whatsapp://send", maps: "geo:0,0",
    "google maps": "geo:0,0", gmail: "mailto:", chrome: "googlechrome://", camera: null, settings: null,
  };
  const NOT_FROM_PAGE = "Android doesn't let a page do this one: do it on the phone.";
  // How a phone action starts, so only these asks take /api/ask (its answers are short and silent, PR 2174 review).
  const ACTION_START = /^(?:(?:please|can you|could you)\s+)?(?:text|message|send|call|ring|phone|dial|directions|navigate|take me|open|launch)\b/i;
  const HOLD_MS = 60000;  // the PC holds a read-back text or call this long (HOLD_SECONDS in arvex/phone_limits.py)
  const ASK_WAIT_MS = 25000;  // the PC gives up at 20 s (ASK_TIMEOUT); a dropped network must not hang the page
  const UNPAIRED = "This phone isn't paired any more. Ask ARVEX for a new code.";
  const NO_ANSWER = "ARVEX didn't answer. Is it running on the PC?";
  const TOO_LONG = "ARVEX took too long to answer. Try again.";
  const OFFLINE = "Not connected to ARVEX yet.";

  function link(action) {
    if (!action || typeof action !== "object") return null;
    const enc = encodeURIComponent;
    switch (action.kind) {
      case "message":  // the PC never sends a number for a text: Messages opens with the words, the person picks who
        return { label: `Open Messages (pick ${action.to})`, href: `sms:?body=${enc(action.text || "")}` };
      case "call":
        if (!action.number) return { label: `Call ${action.to}`, note: "No number on the PC for them: call from your contacts." };
        return { label: `Call ${action.to}`, href: `tel:${enc(action.number)}` };
      case "directions":
        return { label: `Directions to ${action.to}`, href: `geo:0,0?q=${enc(action.to)}` };
      case "open_app": {
        const name = String(action.app || "").toLowerCase();
        if (Object.hasOwn(APPS, name)) {  // never an inherited name like "constructor"
          const href = APPS[name];
          return href ? { label: `Open ${action.app}`, href } : { label: `Open ${action.app}`, note: NOT_FROM_PAGE };
        }
        return { label: `Find ${action.app}`, href: `https://play.google.com/store/search?q=${enc(action.app)}&c=apps` };
      }
      default:
        return { label: String(action.kind || "action"), note: NOT_FROM_PAGE };
    }
  }

  function create({ doc, fetch, getToken, showLines, showError, unpaired, now = Date.now,
                    setTimeout: later = setTimeout, clearTimeout: cancel = clearTimeout }) {
    const box = doc.createElement("div");
    box.className = "phone-actions";
    Object.assign(box.style, { position: "fixed", left: "16px", right: "16px", bottom: "96px", display: "none",
                               flexDirection: "column", gap: "8px", zIndex: "30" });
    doc.body.append(box);
    let replyUntil = 0;  // a read-back may be waiting for its yes until then

    function show(actions) {
      box.replaceChildren();
      for (const action of actions || []) {
        const made = link(action);
        if (!made) continue;
        const el = doc.createElement(made.href ? "a" : "p");
        el.textContent = made.href ? made.label : `${made.label}: ${made.note}`;
        if (made.href) {
          el.href = made.href;
          el.rel = "noopener";
          el.addEventListener("click", () => { box.style.display = "none"; });
        }
        Object.assign(el.style, { padding: "14px", borderRadius: "12px", background: "rgba(40,130,240,0.25)",
                                  color: "inherit", textAlign: "center", textDecoration: "none" });
        box.append(el);
      }
      box.style.display = box.childElementCount ? "flex" : "none";
    }

    // True when this typed ask should go through /api/ask; everything else stays on the socket.
    function wants(text) {
      return ACTION_START.test(String(text || "").trim()) || now() < replyUntil;
    }

    // Resolves true when ARVEX answered; false when the page showed an error instead (the caller keeps the text).
    async function ask(text) {
      show([]);
      const action = ACTION_START.test(text);
      replyUntil = 0;  // the PC drops its hold on any ask, whatever this one is
      const abort = new AbortController();
      const timer = later(() => abort.abort(), ASK_WAIT_MS);
      let response;
      let body = {};
      try {
        response = await fetch("/api/ask", {
          method: "POST", headers: { "Content-Type": "application/json", Authorization: `Bearer ${getToken()}` },
          body: JSON.stringify({ text }), signal: abort.signal,
        });
        body = await response.json().catch(() => ({}));
      } catch (err) {
        showError(abort.signal.aborted ? TOO_LONG : OFFLINE);
        return false;
      } finally {
        cancel(timer);
      }
      if (response.status === 401) {
        unpaired(UNPAIRED);
        return false;
      }
      if (!body || typeof body.reply !== "string") {  // the starter's page while ARVEX is stopped, or a plain-text error
        showError(NO_ANSWER);
        return false;
      }
      showLines(text, body.reply);
      const actions = Array.isArray(body.actions) ? body.actions : [];
      show(actions);
      // An action-shaped ask that came back with nothing to tap is most likely a read-back waiting for its yes.
      if (response.ok && action && !actions.length) replyUntil = now() + HOLD_MS;
      return response.ok;
    }

    return { ask, show, wants, box };
  }

  const isAndroid = (ua) => /Android/.test(ua || "");
  window.ArvexPhoneActions = { link, create, isAndroid, APPS, NOT_FROM_PAGE };
})();
