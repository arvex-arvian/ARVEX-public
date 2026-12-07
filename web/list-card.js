/* The list card (#625): a calm holographic card beside the head that shows a list ARVEX just read out.
   It follows the backend's `list` message ({name, items:[{text, done}], changed} or {hide:true}). It is the shared shell the
   weather, sources, timer and calendar cards will reuse (look numbers are the --card-* tokens in list-card.css).
   With kind "bars" (#788, reply speed) each row is a bar instead; that card is in list-card-bars.js.
   Everything from the backend goes in with textContent, never innerHTML, and a hidden card holds no item text at all. */
(function () {
  "use strict";

  const MAX_ROWS = 8;               // rows including the "+N more" line
  const MAX_ROWS_PORTRAIT = 5;
  const AUTO_HIDE_MS = 12000;       // from the later of "card appeared" and "ARVEX stopped speaking"
  const CHANGED_HOLD_MS = 2500;     // keep in step with --card-changed-hold in list-card.css
  const CLEAR_MS = 260;             // after the fade (--card-out is 220 ms, 200 ms with reduced motion), empty the card
  const SCAN_MS = 400;              // keep in step with --card-scan
  const MAX_ITEMS = 200;            // the list tool caps lists; the face still never trusts the size
  const MAX_TEXT = 120;
  const MAX_NAME = 60;
  const LIMITS = { items: MAX_ITEMS, text: MAX_TEXT, name: MAX_NAME };
  const Bars = window.ArvexListCardBars;  // the bar card, list-card-bars.js, loaded just before this file

  function create({ doc, portrait }) {
    const make = (tag, cls, text) => {
      const el = doc.createElement(tag);
      if (cls) el.className = cls;
      if (text) el.textContent = text;
      return el;
    };

    const card = make("section", "list-card");
    card.setAttribute("role", "complementary");
    card.setAttribute("aria-label", "List");
    doc.body.append(card);

    let current = null;   // {name, items, changed} of the card on screen, null when hidden
    let hideTimer = 0;
    let clearTimer = 0;
    let holdTimer = 0;
    let scanTimer = 0;
    let speaking = false;
    let last = { state: "", detail: "" };  // the previous state message
    let sticky = false;

    const fresh = (s) => s.state === "listening" && s.detail !== "follow-up";  // a new turn began
    const heard = (s) => s.state === "listening" || (s.state === "thinking" && s.detail === "transcribing");
    const maxRows = () => (portrait && portrait() ? MAX_ROWS_PORTRAIT : MAX_ROWS);

    function clean(msg) {
      if (!msg || typeof msg.name !== "string" || !Array.isArray(msg.items)) return null;
      if (msg.kind === "bars") return Bars.clean(msg, LIMITS);
      const items = [];
      for (const it of msg.items.slice(0, MAX_ITEMS)) {
        if (it && typeof it.text === "string" && it.text.trim()) {
          items.push({ text: it.text.slice(0, MAX_TEXT), done: it.done === true });
        }
      }
      const name = msg.name.trim().slice(0, MAX_NAME) || "List";
      return { name: name[0].toUpperCase() + name.slice(1), items, changed: typeof msg.changed === "string" ? msg.changed : null };
    }

    function changedIndex(items, changed) {
      if (!changed) return -1;
      let i = items.findIndex((it) => it.text === changed);
      if (i < 0) {
        const want = changed.trim().toLowerCase();
        i = items.findIndex((it) => it.text.trim().toLowerCase() === want);
      }
      return i;
    }

    /** Paint `current`. While the changed item is held it stays where it was, with its new look, so the eye can follow it.
        Returns true when the changed item is on the card. */
    function paint(holding) {
      if (current.kind === "bars") return Bars.paint(card, make, current, maxRows());
      card.setAttribute("aria-label", "List");
      const { name, items, changed } = current;
      const hit = changedIndex(items, changed);
      const open = items.filter((it) => !it.done);
      const done = items.filter((it) => it.done);
      let ordered = open.concat(done);
      if (holding && hit >= 0 && items[hit].done) {
        // just ticked: show it struck through among the open ones until the hold ends
        ordered = open.concat([items[hit]], done.filter((it) => it !== items[hit]));
      }
      const room = maxRows();
      const shown = ordered.length > room ? ordered.slice(0, room - 1) : ordered;
      const rows = shown.map((it) => {
        const row = make("div", "list-row" + (it.done ? " done" : ""));
        row.append(make("span", "list-dot"), make("span", "list-text", it.text));
        if (holding && hit >= 0 && it === items[hit]) row.classList.add("changed");
        return row;
      });
      if (ordered.length > shown.length) rows.push(make("div", "list-more", `+${ordered.length - shown.length} more`));
      const label = make("div", "list-label", `List · ${open.length} of ${items.length} open`);
      card.replaceChildren(label, make("h2", "list-title", name), ...rows);
      return hit >= 0;
    }

    function armAutoHide() {
      clearTimeout(hideTimer);
      if (!current || sticky || speaking) return;
      hideTimer = setTimeout(() => hide(), AUTO_HIDE_MS);
    }

    function show(msg, opts) {
      const next = clean(msg);
      if (!next) return;
      const replacing = current !== null;
      clearTimeout(clearTimer);
      clearTimeout(holdTimer);
      clearTimeout(scanTimer);
      current = next;
      sticky = !!(opts && opts.sticky);
      if (paint(true)) holdTimer = setTimeout(() => { if (current) paint(false); }, CHANGED_HOLD_MS);
      if (!replacing) {
        card.classList.remove("scan");
        card.classList.add("on", "scan");
        scanTimer = setTimeout(() => card.classList.remove("scan"), SCAN_MS + 50);
      }
      armAutoHide();
    }

    /** Fade out, then empty the card so no item text stays in the DOM. `now` skips the fade. */
    function hide(now) {
      clearTimeout(hideTimer);
      clearTimeout(holdTimer);
      clearTimeout(scanTimer);
      clearTimeout(clearTimer);
      if (current === null) return;
      current = null;
      card.classList.remove("on", "scan");
      if (now) card.replaceChildren();
      else clearTimer = setTimeout(() => card.replaceChildren(), CLEAR_MS);
    }

    /** Called after every `state` message. The clock restarts when speech ends. A fresh turn (wake, hotkey, barge-in) hides
        the card, and so does the user saying something new in the follow-up listen. The follow-up listen itself does not, so
        the card stays readable after "the rest are on screen". UIHub.set_state mirrors this for `list_view`; keep them in step. */
    function onState(state, detail) {
      const was = last;
      last = { state, detail: detail || "" };
      const wasSpeaking = speaking;
      speaking = state === "speaking";
      if (fresh(last) && !fresh(was)) hide();
      else if (state === "thinking" && last.detail !== "transcribing" && heard(was)) hide();
      else if (wasSpeaking && !speaking) armAutoHide();
      else if (speaking) clearTimeout(hideTimer);
    }

    return { show, hide, onState, isOpen: () => current !== null };
  }

  window.ArvexListCard = { create };
})();
