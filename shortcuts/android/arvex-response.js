// ARVEX for Android: the "Run code after execution" script of the HTTP Shortcuts app (#2149).
// Paste it into the ARVEX shortcut's Scripting tab, both "Run on success" and "Run on failure"
// (see shortcuts/android/README.md).
// It speaks ARVEX's reply and opens a phone action in the phone's own app: Messages, Phone, Maps or the app.
// Nothing is sent or dialled here: Messages and Phone open with the words or number filled in, and you press send
// or call yourself. A text or a call only ever comes back after you said "yes" to ARVEX's read-back (#191).
// No token or address is in this file: both live only in the shortcut on your phone.

// A failure with no answer at all (Tailscale off, PC asleep) has no response.
var text = String((typeof response !== "undefined" && response && response.body) || "");
var body = {};
try {
  body = JSON.parse(text || "{}") || {};
} catch (e) {
  body = {};
}

// The PC's two plain-text refusals (arvex/phone_state.py, arvex/phone_routes_ask.py) point at the phone, not Tailscale.
var PLAIN = {
  "Pair this phone first": "This phone isn't paired. Run the ARVEX pairing shortcut again.",
  "Send JSON": "ARVEX couldn't read the question. Check the shortcut's Encode as JSON string option."
};

// A busy (409), slow (504) or "resume at the PC" (403) answer carries its own reply, so it is spoken too.
// Other JSON refusals carry a short `error` written for you.
var reply = typeof body.reply === "string" && body.reply ? body.reply
  : typeof body.error === "string" && body.error ? body.error
  : Object.prototype.hasOwnProperty.call(PLAIN, text.trim()) ? PLAIN[text.trim()]
  : "ARVEX didn't answer. Check that Tailscale is on and this phone is paired.";
speak(reply);

function enc(value) {
  return encodeURIComponent(String(value || ""));
}

// The kinds and their fields come from arvex/phone_actions.py (ACTION_FIELDS). These app addresses are this
// script's own.
var APPS = {
  "spotify": "spotify:", "youtube": "https://www.youtube.com/", "whatsapp": "whatsapp://send",
  "maps": "geo:0,0", "google maps": "geo:0,0", "gmail": "mailto:", "chrome": "googlechrome://"
};

function addressFor(action) {
  if (!action || typeof action !== "object") return null;
  switch (action.kind) {
    case "message":  // the PC sends who it is for (`to`), never a number: you pick them in Messages
      return "sms:?body=" + enc(action.text);
    case "call":
      return action.number ? "tel:" + enc(action.number) : null;
    case "directions":
      return "geo:0,0?q=" + enc(action.to);
    case "open_app": {
      var name = String(action.app || "").toLowerCase();
      var known = Object.prototype.hasOwnProperty.call(APPS, name) ? APPS[name] : null;  // never "constructor"
      return known || "https://play.google.com/store/search?q=" + enc(action.app) + "&c=apps";
    }
    default:
      return null;
  }
}

// Only the first address opens: Android leaves this app for it, and a second one could be lost on the way.
var opened = false;
var actions = Array.isArray(body.actions) ? body.actions : [];
for (var i = 0; i < actions.length; i++) {
  var action = actions[i];
  if (!action || typeof action !== "object" || !action.kind) continue;
  var address = addressFor(action);
  if (address && !opened) {
    opened = true;
    openUrl(address);
    if (action.kind === "message") {
      showToast("ARVEX: pick " + String(action.to || "who it's for") + " in Messages, then press send.");
    }
  } else if (address) {
    showToast("ARVEX: do the " + action.kind + " yourself too; only one app opens at a time.");
  } else if (action.kind === "call") {
    showToast("ARVEX: no number on the PC for " + action.to + ", so call from your contacts.");
  } else {
    showToast("ARVEX: do the " + action.kind + " on the phone; a shortcut can't set it.");
  }
}
