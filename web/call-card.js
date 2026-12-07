/* The call card (#1358): who ARVEX is calling, what for, which stage the call is at and how it ended.
   It follows the backend's `call` message ({id, who, goal, stage, summary?, outcome?, lines?:[[label, text]]} or
   {hide:true}); every message carries the whole card. It reuses the list card's shell and --card-* tokens and shares
   its slot: confirm > call > list. Unlike the list card it stays up for the whole call, and hides 12 s after "ended"
   or "booked", or on {hide:true}. HANG UP sends {type:"call_hangup", id}; the hub decides what that means.
   The backend's text is cleaned again here and goes in with textContent only; a hidden card holds no call text. */
(function () {
  "use strict";

  const STAGES = ["dialing", "on_call", "ended", "redial", "booked"];
  const STAGE_LABELS = ["DIALING", "ON THE CALL", "ENDED", "REDIAL", "BOOKED"];
  const ACTIVE = ["dialing", "on_call", "redial"];  // a call is going on: HANG UP shows and the current chip breathes
  const OUTCOMES = { booked: "Booked", call_back_needed: "Call back needed" };
  const MAX_WHO = 60;
  const MAX_GOAL = 120;
  const MAX_SUMMARY = 160;
  const MAX_LINES = 6;              // keep in step with --call-lines-max in call-card.css
  const MAX_LINES_PORTRAIT = 3;
  const MAX_LABEL = 16;
  const MAX_LINE = 160;
  const MAX_ID = 32;
  const END_HIDE_MS = 12000;        // after "ended" or "booked"
  const HANGUP_GAP_MS = 1000;       // HANG UP sends at most once a second
  const CLEAR_MS = 260;             // after the fade (--card-out), empty the card, as list-card.js does
  const SCAN_MS = 400;              // keep in step with --card-scan
  const HANGUP_NOTE = "Ends ARVEX's part. Hang up on your phone too.";  // until the real stop lands (step 7)

  const str = (v, n) => (typeof v === "string" ? v.trim().slice(0, n) : "");

  /** The card as the face will show it, or null for a message that can't be shown (bad stage, no who). */
  function clean(msg) {
    if (!msg || typeof msg !== "object") return null;
    const who = str(msg.who, MAX_WHO);
    if (!who || !STAGES.includes(msg.stage)) return null;
    const stage = msg.stage;
    let outcome = Object.prototype.hasOwnProperty.call(OUTCOMES, msg.outcome) ? msg.outcome : null;
    if (stage === "booked") outcome = "booked";
    const lines = [];
    for (const line of Array.isArray(msg.lines) ? msg.lines : []) {
      if (Array.isArray(line) && line.length === 2 && typeof line[0] === "string" && typeof line[1] === "string") {
        lines.push([line[0].slice(0, MAX_LABEL), line[1].slice(0, MAX_LINE)]);
      }
    }
    const id = typeof msg.id === "string" && msg.id.length <= MAX_ID && /^[A-Za-z0-9_-]+$/.test(msg.id) ? msg.id : "";
    return { id, who, goal: str(msg.goal, MAX_GOAL), stage, summary: str(msg.summary, MAX_SUMMARY), outcome,
             lines: lines.slice(-MAX_LINES) };
  }

  function create({ doc, portrait, send }) {
    const make = (tag, cls, text) => {
      const el = doc.createElement(tag);
      if (cls) el.className = cls;
      if (text) el.textContent = text;
      return el;
    };

    const card = make("section", "list-card call-card");
    card.setAttribute("role", "complementary");
    card.setAttribute("aria-label", "Call");
    doc.body.append(card);

    let current = null;   // the cleaned card on screen, null when hidden
    let parts = null;     // the card's elements while it is up; rebuilt after a hide, so no text outlives it
    let endTimer = 0;
    let clearTimer = 0;
    let scanTimer = 0;
    let gapTimer = 0;
    let lastHangup = -Infinity;
    let hungUp = "";      // the id of the call HANG UP was pressed for, so its note stays while that call does

    const maxLines = () => (portrait && portrait() ? MAX_LINES_PORTRAIT : MAX_LINES);

    function scan() {
      clearTimeout(scanTimer);
      card.classList.remove("scan");
      void card.offsetWidth;  // restart the sweep on a stage change
      card.classList.add("scan");
      scanTimer = setTimeout(() => card.classList.remove("scan"), SCAN_MS + 50);
    }

    function hangUp() {
      if (!current || !ACTIVE.includes(current.stage)) return;
      const now = Date.now();
      if (now - lastHangup < HANGUP_GAP_MS) return;
      lastHangup = now;
      hungUp = current.id;
      send({ type: "call_hangup", id: current.id });
      parts.button.disabled = true;
      clearTimeout(gapTimer);
      gapTimer = setTimeout(() => { if (parts) parts.button.disabled = false; }, HANGUP_GAP_MS);
      parts.note.hidden = false;
    }

    function build() {
      const chips = STAGE_LABELS.map((label, i) => {
        const chip = make("span", "call-chip", label);
        chip.dataset.stage = STAGES[i];
        return chip;
      });
      const stages = make("div", "call-stages");
      stages.append(...chips);
      const button = make("button", "call-hangup", "HANG UP");
      button.type = "button";
      button.addEventListener("click", hangUp);
      parts = { title: make("h2", "list-title"), goal: make("p", "call-goal"), chips, foot: make("div", "call-foot"),
                lines: make("div", "call-lines"), button, note: make("p", "call-note", HANGUP_NOTE) };
      parts.note.hidden = true;
      card.replaceChildren(make("div", "list-label", "Call"), parts.title, parts.goal, stages, parts.foot, parts.lines,
                           button, parts.note);
    }

    function paint(fade) {
      const { who, goal, stage, summary, outcome, lines } = current;
      const at = STAGES.indexOf(stage);
      const active = ACTIVE.includes(stage);
      const over = stage === "ended" || stage === "booked";
      parts.title.textContent = who;
      parts.goal.textContent = goal;
      parts.goal.hidden = !goal;
      parts.chips.forEach((chip, i) => {
        chip.className = "call-chip" + (i < at ? " done" : "") + (i === at ? " on" : "") +
          (i === at && active ? " live" : "");
      });
      const foot = [];
      if (over && summary) foot.push(make("span", "call-summary", summary));
      if (over && outcome) foot.push(make("span", `call-tag ${outcome}`, OUTCOMES[outcome]));
      parts.foot.replaceChildren(...foot);
      parts.foot.hidden = foot.length === 0;
      parts.lines.replaceChildren(...lines.slice(-maxLines()).map(([label, text]) => {
        const row = make("div", "call-line");
        row.append(make("span", "call-line-label", label), make("span", "call-line-text", text));
        return row;
      }));
      parts.lines.hidden = lines.length === 0;
      parts.button.hidden = !active;
      parts.note.hidden = !(hungUp && hungUp === current.id);
      for (const el of [parts.foot, parts.lines]) el.classList.toggle("fade", fade);
    }

    /** Show or update the card from a `call` message. Returns false for one that can't be shown. */
    function show(msg) {
      const next = clean(msg);
      if (!next) return false;
      const was = current;
      clearTimeout(clearTimer);
      clearTimeout(endTimer);
      if (!parts) build();
      if (was && was.id !== next.id) hungUp = "";  // a new call: the last one's note doesn't apply
      current = next;
      paint(!!was && was.stage !== next.stage);
      card.classList.add("on");
      doc.body.classList.add("calling");
      if (!was || was.stage !== next.stage) scan();
      if (next.stage === "ended" || next.stage === "booked") endTimer = setTimeout(() => hide(), END_HIDE_MS);
      return true;
    }

    /** Fade out, then empty the card so no call text stays in the DOM. `now` skips the fade. */
    function hide(now) {
      clearTimeout(endTimer);
      clearTimeout(scanTimer);
      clearTimeout(gapTimer);
      const empty = () => { clearTimeout(clearTimer); card.replaceChildren(); parts = null; };
      if (current === null) {  // already hidden; still fading, a `now` empties it at once
        if (now && parts) empty();
        return;
      }
      clearTimeout(clearTimer);
      current = null;
      card.classList.remove("on", "scan");
      doc.body.classList.remove("calling");
      if (now) empty();
      else clearTimer = setTimeout(empty, CLEAR_MS);
    }

    /** True when the key belongs to the card (Enter or Space on its focused button), so the page leaves it alone. */
    function ownsKey(e) {
      return !!parts && doc.activeElement === parts.button && (e.key === "Enter" || e.code === "Space" || e.key === " ");
    }

    return { show, hide, ownsKey, isOpen: () => current !== null };
  }

  window.ArvexCallCard = { create, STAGES };
})();
