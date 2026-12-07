/* The bar card (#788, reply speed): the list card (list-card.js) with kind "bars", where each row is a bar instead.
   It follows the backend's `list` message {name, kind:"bars", label, items:[{text, value, today}], ref, note, slow},
   with a dashed tick at `ref` across the bars. Load it before list-card.js, which calls clean() and paint().
   Everything from the backend goes in with textContent, never innerHTML. */
(function () {
  "use strict";

  const MAX_BARS = 7;               // rows on a bar card (portrait: MAX_ROWS_PORTRAIT in list-card.js)
  const MAX_SECONDS = 30;           // a bar value is clamped to 0..30
  const BAR_MIN_SCALE = 2.0;        // seconds: the full bar width is never less, so a good week doesn't fill the card

  const seconds = (v) => (typeof v === "number" && Number.isFinite(v) ? Math.min(Math.max(v, 0), MAX_SECONDS) : null);
  const str = (v, n) => (typeof v === "string" ? v.slice(0, n) : "");

  /** `msg` already has a string name and an items array. `limits` are the list card's {items, text, name} caps. */
  function clean(msg, limits) {
    const items = [];
    for (const it of msg.items.slice(0, limits.items)) {
      const value = it ? seconds(it.value) : null;
      if (value !== null && typeof it.text === "string" && it.text.trim()) {
        items.push({ text: it.text.slice(0, limits.name), value, today: it.today === true });
      }
    }
    return { kind: "bars", name: msg.name.trim().slice(0, limits.name) || "Chart", items, changed: null,
             label: str(msg.label, limits.name) || "Chart", ref: seconds(msg.ref), note: str(msg.note, limits.text),
             slow: msg.slow === true };
  }

  /** A bar card: oldest row first, so the eye ends on today. Widths are a share of max(1.1 x the largest value,
      BAR_MIN_SCALE). Returns false: a bar card has no changed item to hold. */
  function paint(card, make, current, maxRows) {
    const { name, items, label, ref, note, slow } = current;
    const shown = items.slice(-Math.min(maxRows, MAX_BARS));
    const top = Math.max(BAR_MIN_SCALE, 1.1 * Math.max(0, ...shown.map((it) => it.value)));
    const share = (v) => Math.min(v / top, 1);
    const rows = shown.map((it, i) => {
      const row = make("div", "list-row bar-row" + (it.today ? " today changed" : ""));
      const track = make("span", "bar-track");
      const fill = make("span", "bar-fill");
      fill.style.setProperty("--bar", share(it.value).toFixed(3));
      fill.style.setProperty("--i", String(i));
      track.append(fill);
      if (ref !== null) {
        const tick = make("span", "bar-tick");
        tick.style.left = `${(share(ref) * 100).toFixed(1)}%`;
        track.append(tick);
      }
      row.append(make("span", "bar-day", it.text), track, make("span", "bar-value", `${it.value.toFixed(1)} s`));
      return row;
    });
    const parts = [make("div", "list-label", label), make("h2", "list-title", name), ...rows];
    if (note || slow) {
      const foot = make("div", "list-more bar-note");
      if (slow) foot.append(make("span", "bar-slow", note ? "Slower than usual · " : "Slower than usual"));
      if (note) foot.append(make("span", "", note));
      parts.push(foot);
    }
    card.setAttribute("aria-label", label.split(" · ")[0]);
    card.replaceChildren(...parts);
    return false;
  }

  window.ArvexListCardBars = { clean, paint };
})();
