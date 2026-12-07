/* The TV's alert cards (#84). They follow the `alert` / `alert_dismiss` shapes in arvex/tvboard.py: on the main face
   from the WebSocket, on a side screen from /health → tv (web/tv-board.js wires both). At most 3 cards, newest on
   top and full, older ones compact. A normal card holds `hold_s` (20 s) from its `at` with a drain bar, then collapses
   into the "Last alert" line; an urgent one stays until the server sends `alert_dismiss`. Colour only: red for bad or
   urgent, green for done, cyan otherwise, never orange. Text goes in with textContent, never innerHTML, and nothing
   here touches body[data-state] or --state-accent. */
(function () {
  "use strict";

  const ALERT_MAX = 3;          // MAX_CARDS in arvex/tvboard_text.py
  const HOLD_DEFAULT_S = 20;    // HOLD_SECONDS there; a private event carries no hold_s
  const OUT_MS = 300;           // keep in step with --alert-out in alert-card.css
  const BAD = /fail|error|\bred\b|\bdown\b/i;  // the ui-designer's title words; a wrong guess only changes the colour
  const GOOD = /finish|passed|\bdone\b/i;
  const TONES = ["bad", "good"];  // a `tone` from the backend, if it ever sends one, beats the words
  const GLYPH = { urgent: "!", bad: "✕", good: "✓" };

  const clockText = (at) => new Date(at * 1000).toLocaleTimeString([], { hour: "2-digit", minute: "2-digit" });
  const newAlerts = (n) => `${n} new ${n === 1 ? "alert" : "alerts"}`;

  function valid(msg) {
    if (!msg || typeof msg.id !== "string" || !msg.id || !Number.isFinite(msg.at)) return false;
    return msg.private === true || (typeof msg.title === "string" && typeof msg.text === "string");
  }

  function toneOf(msg) {
    if (msg.private === true) return "";  // no title, so no guess: private cards stay cyan
    if (TONES.includes(msg.tone)) return msg.tone;
    if (msg.urgent === true || BAD.test(msg.title)) return "bad";
    return GOOD.test(msg.title) ? "good" : "";
  }

  /** `doc` is the page's document. Returns the stack's controls; the "Last alert" line is `lastLine`, which
      web/tv-strip.js puts at the top of its bottom block. */
  function create({ doc }) {
    const make = (tag, cls, text) => {
      const el = doc.createElement(tag);
      if (cls) el.className = cls;
      if (text) el.textContent = text;
      return el;
    };
    const stack = make("section", "alert-stack");
    stack.setAttribute("aria-label", "Alerts");
    stack.setAttribute("aria-live", "polite");
    const lastLine = make("div", "alert-last");
    lastLine.hidden = true;
    doc.body.append(stack);

    let cards = [];        // live cards, oldest first: {id, key, el, at, title, urgent, private, timer}
    let last = null;       // the newest alert that is no longer a card: {id, title, at}
    let privateNow = false;  // the newest alert came private: the "Last alert" line drops its title too
    // The main face isn't told when privacy flips with no card up, so it never puts a title on the "Last alert"
    // line. A side screen gets /health → tv.last, which the server sends without a title while private.
    let serverTitles = false;

    function paintLast() {
      lastLine.hidden = !last;
      if (!last) {
        lastLine.textContent = "";  // no old title left in the page, even hidden
        return;
      }
      const title = last.title && !privateNow ? [last.title] : [];
      lastLine.textContent = ["Last alert", ...title, clockText(last.at)].join(" · ");
    }

    function lastTitle(alert) {
      return serverTitles && alert.private !== true ? alert.title : "";
    }

    function paint() {
      cards.forEach((c, i) => c.el.classList.toggle("full", i === cards.length - 1));
      doc.body.classList.toggle("alerting", cards.length > 0);  // shows "A dismiss alert" in the keys row
    }

    function drop(card) {
      cards = cards.filter((c) => c !== card);
      clearTimeout(card.timer);
    }

    /** Into the "Last alert" line: fades and folds away, or slides right first when dismissed. */
    function collapse(card, dismissed) {
      drop(card);
      card.el.classList.add("out");
      if (dismissed) card.el.classList.add("dismissed");
      setTimeout(() => card.el.remove(), OUT_MS);
      if (!last || card.at >= last.at) last = { id: card.id, title: lastTitle(card), at: card.at };
      paint();
      paintLast();
    }

    function build(msg, tone) {
      const el = make("article", "alert-card");
      el.dataset.id = msg.id;
      el.dataset.tone = tone;
      el.classList.toggle("urgent", msg.urgent === true);
      el.classList.toggle("private", msg.private === true);
      const head = make("div", "alert-head");
      const glyph = msg.urgent === true && msg.private !== true ? GLYPH.urgent : GLYPH[tone] || "";
      if (glyph) head.append(make("span", "alert-glyph", glyph));
      const count = Number.isInteger(msg.count) && msg.count > 0 ? msg.count : 1;
      head.append(make("span", "alert-title", msg.private === true ? newAlerts(count) : msg.title),
                  make("span", "alert-time", clockText(msg.at)));
      el.append(head);
      if (msg.private !== true) el.append(make("p", "alert-body", msg.text));
      return el;
    }

    /** One `alert` message. False when it is malformed or its hold is already over. */
    function show(msg) {
      if (!valid(msg)) return false;
      // The same card again in its private (or full) form: swap at once, even one still fading out, so its old
      // title is never left on the screen.
      const old = cards.find((c) => c.id === msg.id);
      if (old) drop(old);
      for (const el of Array.from(stack.children)) if (el.dataset.id === msg.id) el.remove();
      privateNow = msg.private === true;
      const urgent = msg.urgent === true;
      const hold = urgent ? 0 : Number(msg.hold_s) > 0 ? Number(msg.hold_s) : HOLD_DEFAULT_S;
      const left = hold ? Math.min(hold * 1000, msg.at * 1000 + hold * 1000 - Date.now()) : Infinity;
      if (left <= 0) {  // its 20 s are over already (a late poll): straight into the "Last alert" line
        if (!last || msg.at >= last.at) last = { id: msg.id, title: lastTitle(msg), at: msg.at };
        paint();
        paintLast();
        return false;
      }
      const card = { id: msg.id, key: keyOf(msg), el: build(msg, toneOf(msg)), at: msg.at, title: msg.title,
                     urgent, private: msg.private === true, timer: 0 };
      if (hold) {
        const bar = make("div", "alert-bar");
        bar.append(make("div", "alert-fill"));
        card.el.append(bar);
        card.el.style.setProperty("--alert-hold", `${hold}s`);
        card.el.style.setProperty("--alert-steps", String(Math.round(hold)));
        card.el.style.setProperty("--alert-delay", `${Math.round(left - hold * 1000)}ms`);  // a reload starts part-way
        card.timer = setTimeout(() => collapse(card, false), left);
      }
      if (last && last.id === msg.id) last = null;  // it is a card again
      cards.push(card);
      stack.prepend(card.el);
      while (cards.length > ALERT_MAX) {  // the oldest normal card goes first; an urgent one only when all are urgent
        const normal = cards.slice(0, -1).find((c) => !c.urgent);
        collapse(normal || cards[0], false);
      }
      paint();
      paintLast();
      return true;
    }

    /** `alert_dismiss`: "OK", "dismiss", "I've seen it" or the A key, as the server decided. */
    function dismiss(id) {
      const card = cards.find((c) => c.id === id);
      if (!card) return false;
      collapse(card, true);
      return true;
    }

    /** A side screen's copy (/health → tv): the cards in `alerts` and the server's "last" line. */
    function apply(alerts, serverLast) {
      serverTitles = true;
      const wanted = (Array.isArray(alerts) ? alerts : []).filter(valid);
      const ids = new Set(wanted.map((m) => m.id));
      for (const card of cards.slice()) if (!ids.has(card.id)) collapse(card, false);
      for (const msg of wanted) if (!cards.some((c) => c.key === keyOf(msg))) show(msg);
      if (serverLast && Number.isFinite(serverLast.at) && !cards.some((c) => c.at === serverLast.at)) {
        last = { id: "", title: typeof serverLast.title === "string" ? serverLast.title : "", at: serverLast.at };
      }
      paintLast();
    }

    /** The link dropped: nothing can dismiss a card now, so every card collapses into the "Last alert" line. */
    function reset() {
      for (const card of cards.slice()) collapse(card, false);
    }

    /** Not the TV any more (a side screen): everything goes at once, the "Last alert" line too. */
    function clear() {
      for (const card of cards.slice()) drop(card);
      stack.replaceChildren();  // the ones still fading out too
      last = null;
      privateNow = false;
      paint();
      paintLast();
    }

    return {
      show, dismiss, apply, reset, clear, lastLine,
      newest: () => (cards.length ? cards[cards.length - 1].id : null),
      isOpen: () => cards.length > 0,
    };
  }

  function keyOf(msg) {
    return msg.id + (msg.private === true ? "#private" : "");
  }

  window.ArvexAlertCard = { create, ALERT_MAX, HOLD_DEFAULT_S };
})();
