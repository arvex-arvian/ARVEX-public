/* The confirmation card and the action strip (#49), shared by all four face designs.
   The card follows the backend's `confirm` / `confirm_done` messages (docs/design/tools-and-permissions.md §6): it shows
   the `summary` word for word, a Yes and No button (STRONG: no Yes), and a countdown. A click only sends `confirm_reply`;
   the server decides, and it ignores a click that tries to approve a STRONG action. The strip follows `action` and `job`.
   Everything from the backend goes in with textContent, never innerHTML, and the card never sees raw tool arguments. */
(function () {
  "use strict";

  const OUTCOME_WORDS = { approved: "Done", denied: "Cancelled", cancelled: "Cancelled", timeout: "No answer" };
  const LABEL = { confirm: "Shall I go ahead?", strong: "Can't be undone" };
  const STRONG_HINT = "Say “yes, do it”";
  const DEFAULT_TIMEOUT_S = 10;  // ANSWER_SECONDS in arvex/confirm.py; the message carries the real value
  const MAX_TIMEOUT_S = 120;
  const SOON_S = 3;              // the bar turns pale for the last seconds
  const OUTCOME_HOLD_MS = 700;   // keep in step with --confirm-hold in style.css
  const HINT_FLASH_MS = 300;

  function create({ doc, send, setConfirming, reducedMotion }) {
    const make = (tag, cls, text) => {
      const el = doc.createElement(tag);
      if (cls) el.className = cls;
      if (text) el.textContent = text;
      return el;
    };

    // ---- the card ----
    const card = make("section", "confirm-card");
    card.setAttribute("role", "alertdialog");
    card.setAttribute("aria-live", "assertive");
    const label = make("div", "confirm-label");
    const summary = make("p", "confirm-summary");
    const buttons = make("div", "confirm-buttons");
    const yes = make("button", "confirm-btn yes", "Yes · Y");
    const no = make("button", "confirm-btn no", "No · Esc");
    const hint = make("span", "confirm-hint", STRONG_HINT);
    yes.type = "button";
    no.type = "button";
    buttons.append(yes, hint, no);
    const bar = make("div", "confirm-bar");
    const fill = make("div", "confirm-fill");
    bar.append(fill);
    const secs = make("span", "confirm-secs");
    const clock = make("div", "confirm-clock");
    clock.append(bar, secs);
    card.append(label, summary, buttons, clock);

    // ---- the strip (web/confirm-strip.js) ----
    const strip = window.ArvexActionStrip.create({ make });

    doc.body.append(card, strip.el);

    // ---- card state ----
    let open = null;  // {id, tier, timeout, startedAt}
    let tickTimer = 0;
    let closeTimer = 0;
    let hintTimer = 0;
    const stepEvery = () => (reducedMotion && reducedMotion() ? 1000 : 100);

    function reply(approved) {
      if (open) send({ type: "confirm_reply", id: open.id, approved });
    }
    yes.addEventListener("click", (e) => { e.stopPropagation(); if (open && open.tier !== "strong") reply(true); });
    no.addEventListener("click", (e) => { e.stopPropagation(); reply(false); });

    function paintClock(nowMs) {
      if (!open) return;
      if (open.startedAt === null) {  // the question is still being spoken: full and still
        fill.style.setProperty("transform", "scaleX(1)");
        secs.textContent = `${Math.ceil(open.timeout)} s`;
        return;
      }
      const left = Math.max(0, open.timeout - (nowMs - open.startedAt) / 1000);
      fill.style.setProperty("transform", `scaleX(${left / open.timeout})`);
      secs.textContent = `${Math.ceil(left)} s`;
      card.classList.toggle("soon", left <= SOON_S);
    }

    function startCountdown(nowMs) {
      if (!open || open.startedAt !== null) return;
      open.startedAt = nowMs;
      paintClock(nowMs);
      clearInterval(tickTimer);
      tickTimer = setInterval(() => paintClock(Date.now()), stepEvery());
    }

    function show(msg) {
      if (!msg || typeof msg.id !== "string" || !msg.id || typeof msg.summary !== "string") return;
      clearTimeout(closeTimer);
      clearInterval(tickTimer);
      const strong = msg.tier === "strong";
      const t = Number(msg.timeout);
      open = {
        id: msg.id, tier: strong ? "strong" : "confirm", startedAt: null,
        timeout: t > 0 ? Math.min(t, MAX_TIMEOUT_S) : DEFAULT_TIMEOUT_S,
      };
      card.dataset.tier = open.tier;
      delete card.dataset.outcome;
      card.classList.remove("soon");
      label.textContent = LABEL[open.tier];
      summary.textContent = msg.summary;  // word for word
      yes.hidden = strong;
      hint.hidden = !strong;
      paintClock(0);
      card.classList.add("on");
      setConfirming(true);
    }

    function done(msg) {
      // Always closes, even when the id isn't the open card's: a stuck card would look like a pending approval.
      clearInterval(tickTimer);
      clearTimeout(closeTimer);
      setConfirming(false);
      if (!open && !card.classList.contains("on")) return;
      open = null;
      const outcome = Object.prototype.hasOwnProperty.call(OUTCOME_WORDS, msg && msg.outcome) ? msg.outcome : "cancelled";
      card.dataset.outcome = outcome;
      label.textContent = OUTCOME_WORDS[outcome];
      closeTimer = setTimeout(() => card.classList.remove("on"), OUTCOME_HOLD_MS);
    }

    /** Close at once, with no outcome word: the link dropped, so nothing can answer it. */
    function reset() {
      clearInterval(tickTimer);
      clearTimeout(closeTimer);
      open = null;
      card.classList.remove("on");
      setConfirming(false);
      strip.reset();
    }

    /** Called after every `state` message. The countdown starts when the answer window opens. */
    function onState(state, detail) {
      if (open && state === "listening" && (detail === "confirm" || open.fromHello)) startCountdown(Date.now());
    }

    /** The hello a reloaded page gets carries the open card; the countdown starts when it next listens. */
    function restore(msg, state) {
      show(msg);
      if (open) {
        open.fromHello = true;
        onState(state, "");
      }
    }

    /** Y answers a CONFIRM card, N refuses; Space and Esc keep their usual job (they are TAP and ESCAPE already).
        Returns true when the key was used. */
    function key(e) {
      if (!open) return false;
      if (e.key === "y" || e.key === "Y") {
        if (open.tier === "strong") {  // a key must never approve a STRONG action: only brighten the hint
          hint.classList.add("flash");
          clearTimeout(hintTimer);
          hintTimer = setTimeout(() => hint.classList.remove("flash"), HINT_FLASH_MS);
        } else {
          reply(true);
        }
        return true;
      }
      if (e.key === "n" || e.key === "N") {
        reply(false);
        return true;
      }
      return false;
    }

    return {
      show, done, reset, restore, onState, key, onAction: strip.onAction, onJob: strip.onJob,
      isOpen: () => open !== null,
      get tier() { return open ? open.tier : ""; },
    };
  }

  window.ArvexConfirmCard = { create };
})();
