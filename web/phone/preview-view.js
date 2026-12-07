/* The Short preview's text sections (moved out of preview.js, #1783): the script, captions, credits, AI label and
 * the pinned-comment boxes. preview.js creates it with its deps and a `page` that gives the Short's current data
 * and its el/clear helpers. Everything from the PC is set with textContent. */
"use strict";

(function (root) {
  const { LINES } = root.ArvexPreviewLines;

  /* deps: as preview.js; page: { data (getter), el, clear } */
  function create(deps, page) {
    const $ = deps.byId;
    const { el, clear } = page;

    function sections() {
      const data = page.data;
      const script = (data && data.script) || {};
      const box = $("pv-script");
      clear(box);
      const point = Array.isArray(script.point) ? script.point.map(String) : [];
      const lines = [String(script.hook || ""), ...point, String(script.end_line || "")];
      // A dialogue Short (#1108) names who says each line; any other Short, or labels that don't fit, shows bare lines.
      const who = Array.isArray(script.speakers) && script.speakers.length === lines.length ? script.speakers : null;
      lines.forEach((text, i) => box.appendChild(who ? spoken(String(who[i]), text) : el("p", "pv-line", text)));
      $("pv-captions").textContent = data && data.captions ? String(data.captions) : "not made yet";
      const credits = $("pv-credits");
      clear(credits);
      const list = (data && data.credits) || [];
      if (!list.length) credits.appendChild(el("li", "empty", "No outside clips."));
      for (const c of list) {
        // The link is plain text, not tappable: it came from a stock site, not from Dilshan.
        credits.appendChild(el("li", "", `Line ${c.line ?? "?"} · ${c.who || "unknown"} · ${c.licence || ""} · ${c.link || ""}`));
      }
      $("pv-ai").textContent = data ? String(data.ai_label || "") : "";
      $("pv-channel").textContent = data ? String(data.channel || "no channel") : "";
      $("pv-topic").textContent = data ? String(data.topic || "") : "";
    }

    /* One dialogue line: "BYTE:" in bold, then the line, both as text. */
    function spoken(label, text) {
      const p = el("p", "pv-line");
      p.appendChild(el("b", "", `${label}:`));
      p.appendChild(el("span", "", ` ${text}`));
      return p;
    }

    /* A Short cut from a long video (#1115): the pinned-comment text for Dilshan to post and pin himself (YouTube's
     * API can't pin, and nothing here posts), or why it can't be approved yet. The copy button only copies. */
    function fullVideo() {
      const data = page.data;
      const full = data && data.full_video;
      const box = $("pv-full");
      box.hidden = !full;
      if (!full) return;
      const link = typeof full.link === "string" ? full.link : "";
      const pin = link ? `Full video: ${link}` : "";
      $("pv-full-text").textContent = pin
        ? `${pin} · long video public ${String(full.long_at || "")}`
        : `Can't be approved yet: ${String(full.blocker || LINES.noLink)}.`;
      const copy = $("pv-full-copy");
      copy.hidden = !pin || !deps.copyText;
      copy.onclick = () => (pin && deps.copyText ? deps.copyText(pin) : null);
    }

    /* Any other Short's pinned comment (#1123): its question, with "Comment GUIDE…" when that channel has a guide.
     * Dilshan posts and pins it himself; the copy button only copies. A cut shows its own box above instead. */
    function pinned() {
      const data = page.data;
      const pin = data && !data.full_video && typeof data.pinned_comment === "string" ? data.pinned_comment : "";
      $("pv-pin").hidden = !pin;
      $("pv-pin-text").textContent = pin;
      const copy = $("pv-pin-copy");
      copy.hidden = !pin || !deps.copyText;
      copy.onclick = () => (pin && deps.copyText ? deps.copyText(pin) : null);
    }

    return { sections, fullVideo, pinned };
  }

  root.ArvexPreviewView = { create };
})(typeof window !== "undefined" ? window : globalThis);
