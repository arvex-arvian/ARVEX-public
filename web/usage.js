/* The private usage page (#966): reads /api/usage and draws one card per period with a bar per source.
   Everything goes in with textContent; the bar widths are set on the element, never through HTML. */
(function () {
  "use strict";

  const PERIODS = [["today", "Today"], ["week", "This week"], ["month", "This month"]];
  const SOURCES = [["api", "API"], ["max", "Max plan"], ["free", "Free models"]];
  const el = (tag, cls, text) => {
    const node = document.createElement(tag);
    if (cls) node.className = cls;
    if (text !== undefined) node.textContent = text;
    return node;
  };
  const num = (v) => (typeof v === "number" && Number.isFinite(v) ? v : 0);
  const money = (v) => "$" + num(v).toFixed(2);

  function card(name, data) {
    const box = el("section", "period");
    box.append(el("h2", "", name));
    let calls = 0;
    for (const [key, label] of SOURCES) {
      const s = (data && data[key]) || {};
      calls += num(s.calls);
      const row = el("div", "row");
      const text = el("div", "label");
      const extra = key === "free" ? "" : key === "max" ? " · saved " + money(s.cost_usd) : " · " + money(s.cost_usd);
      const n = num(s.calls);
      text.append(el("span", "", label), el("span", "meta", num(s.share) + "% · " + n + (n === 1 ? " call" : " calls") + extra));
      const track = el("div", "track");
      const bar = el("div", "bar w-" + key);
      bar.style.width = Math.min(100, Math.max(0, num(s.share))) + "%";
      track.append(bar);
      row.append(text, track);
      box.append(row);
    }
    if (calls === 0) box.append(el("p", "meta", "Nothing used yet."));
    return box;
  }

  fetch("/api/usage", { cache: "no-store" })
    .then((r) => { if (!r.ok) throw new Error(String(r.status)); return r.json(); })
    .then((data) => {
      const root = document.getElementById("periods");
      root.replaceChildren(...PERIODS.map(([key, name]) => card(name, data[key])));
    })
    .catch(() => { document.getElementById("error").hidden = false; });
})();
