/* The TV board (#84): the alert cards (web/alert-card.js) and the TV job strip (web/tv-strip.js) together.
   The main face feeds it the backend's `alert`, `alert_dismiss` and `job` messages and the A key (app.js); a side
   screen feeds it /health → tv (screen.js). The server alone decides which page is the TV and sends the shapes in
   arvex/tvboard.py; this page never makes up a message of its own beyond the A key's `alert_dismiss`. */
(function () {
  "use strict";

  /** `send` sends one message to ARVEX (the main face only; a side screen has no WebSocket and takes no keys). */
  function create({ doc, send }) {
    const cards = window.ArvexAlertCard.create({ doc });
    const strip = window.ArvexTvStrip.create({ doc, lastLine: cards.lastLine });
    let version = null;  // the side screen's last drawn tv.v

    /** The main face. The server sends alerts only to the face that is the TV, so a shown alert turns on the
        TV size (body.tv); `data-layout="tv"` (#83) gives the same size before any alert comes. */
    function handle(msg) {
      if (!msg) return;
      if (msg.type === "alert") {
        if (cards.show(msg)) doc.body.classList.add("tv");
      } else if (msg.type === "alert_dismiss") {
        cards.dismiss(msg.id);
      } else if (msg.type === "job") {
        strip.onJob(msg);
      }
    }

    /** A on the main face asks ARVEX to dismiss the newest card; the card goes when the server's
        `alert_dismiss` comes back. True when the key was used. */
    function key(e) {
      if (e.key !== "a" && e.key !== "A") return false;
      const id = cards.newest();
      if (!id) return false;
      if (e.repeat) return true;  // a held A dismisses one card, not one after another as each echo comes back
      send({ type: "alert_dismiss", id });
      return true;
    }

    /** The link dropped: no card can be dismissed now, so they all collapse into "Last alert". The TV size goes too,
        since the TV may be another screen by the time the link is back; `data-layout="tv"` still gives TV mode. */
    function reset() {
      cards.reset();
      strip.reset();
      doc.body.classList.remove("tv");
    }

    /** A side screen's /health poll: draws `tv` only when it names this screen, and redraws only when tv.v moves. */
    function set(tv, number) {
      if (!tv || !number || String(tv.screen) !== String(number)) {
        if (version !== null) {
          cards.clear();
          strip.reset();
          doc.body.classList.remove("tv");
          version = null;
        }
        return;
      }
      const v = String(tv.v);
      if (v === version) return;
      version = v;
      doc.body.classList.add("tv");
      cards.apply(tv.alerts, tv.last);
      strip.apply(tv.jobs, tv.running);
    }

    return { handle, key, reset, set, isOpen: cards.isOpen };
  }

  window.ArvexTvBoard = { create };
})();
