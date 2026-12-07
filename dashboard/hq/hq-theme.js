"use strict";
/* ARVEX HQ: screen-look themes on HQ opened on this PC (#1239).
 *
 * ARVEX's theme message is {type: "theme", name, palette}, the shape arvex/themes.py message() builds; a null palette
 * is "theme off". HQ on this PC gets it on its own theme-only socket, /levels?only=theme (below), open on every tab:
 * once on connecting and again on each change. The tailnet page never connects, so it keeps its normal colours.
 *
 * Only the accents change (ui-designer, #1239): --cy <- listen and --gold <- secondary where the page defines them,
 * and the page background (--bg1, --bg2), all in the dark look only, so the LIGHT/DARK button keeps working. --ink,
 * --dim, the warning and status colours never change. The colours go into one <style id="hq-theme">; "theme off"
 * removes it, so today's colours come back exactly.
 */
(function () {
  const SLOTS = ["primary", "secondary", "listen", "think", "speak", "core", "glow", "background"];
  const HEX = /^#[0-9a-f]{6}$/;
  const STYLE_ID = "hq-theme";
  // every place the page sets its own --cy and --gold (hq.css, hq-gallery.css, hq-map.css), more specific, dark look
  // only: in LIGHT the page keeps its own colours (readability first) and going back to DARK shows the theme again
  const ACCENT_SCOPES = ["#v-cards", "#v-gallery", ".mp", "#panel"].map((s) => "body:not(.hq-light) " + s).join(",");
  const BG1_MIX = 0.2; // --bg1 is the background mixed this far toward the secondary colour
  const THEME_QUERY = "?only=theme", RETRY_MS = 15e3; // the theme-only /levels socket (arvex/levels_theme.py)

  // true when `palette` has exactly the 8 slots, each "#rrggbb" (the same check as arvex/themes.py valid())
  function valid(palette) {
    if (!palette || typeof palette !== "object" || Array.isArray(palette)) return false;
    const keys = Object.keys(palette);
    return keys.length === SLOTS.length && SLOTS.every((s) => typeof palette[s] === "string" && HEX.test(palette[s]));
  }

  // "#rrggbb" a fraction `t` of the way from `a` to `b`
  function mix(a, b, t) {
    let out = "#";
    for (const at of [1, 3, 5]) {
      const x = parseInt(a.slice(at, at + 2), 16), y = parseInt(b.slice(at, at + 2), 16);
      out += Math.round(x + (y - x) * t).toString(16).padStart(2, "0");
    }
    return out;
  }

  // the stylesheet for a checked palette; built only from "#rrggbb" values, never from other text in the message
  function rules(palette) {
    return ACCENT_SCOPES + "{--cy:" + palette.listen + ";--gold:" + palette.secondary + "}\n"
      + "body:not(.hq-light){--bg1:" + mix(palette.background, palette.secondary, BG1_MIX)
      + ";--bg2:" + palette.background + "}";
  }

  // shows `palette`, or the normal colours for null; a palette that doesn't check out changes nothing and gives false
  function apply(palette) {
    let style = document.getElementById(STYLE_ID);
    if (palette === null) {
      if (style) style.remove();
      return true;
    }
    if (!valid(palette)) return false;
    if (!style) {
      style = document.createElement("style");
      style.id = STYLE_ID;
      document.head.appendChild(style); // after the page's own stylesheets
    }
    style.textContent = rules(palette);
    return true;
  }

  // one message from ARVEX's socket: applies it when it is a theme message, and says whether it was
  function onMessage(text) {
    let m;
    try { m = JSON.parse(text); } catch (e) { return false; }
    if (!m || typeof m !== "object" || m.type !== "theme" || !("palette" in m)) return false;
    return apply(m.palette);
  }

  // HQ on this PC keeps one theme-only socket open on every tab, so the theme follows ARVEX whatever tab is open. The
  // tailnet page gets no address (levelsUrl is null off this PC) and opens nothing. Retries every 15 s while visible.
  const L = { ws: null, timer: null };
  function themeUrl(hostname) {
    const base = globalThis.HQ_LEVELS ? globalThis.HQ_LEVELS.levelsUrl(hostname) : null;
    return base === null ? null : base + THEME_QUERY;
  }
  function connect() {
    clearTimeout(L.timer);
    L.timer = null;
    if (L.ws || document.hidden) return;
    const url = themeUrl(location.hostname);
    if (url === null) return;
    let ws;
    try { ws = new WebSocket(url); } catch (e) { retry(); return; }
    L.ws = ws;
    ws.onmessage = (m) => { if (L.ws === ws) onMessage(m.data); };
    ws.onclose = () => { if (L.ws !== ws) return; L.ws = null; retry(); };
    ws.onerror = () => {}; // quiet: onclose follows and retries
  }
  function retry() { if (!document.hidden && !L.timer) L.timer = setTimeout(connect, RETRY_MS); }
  function start() {
    document.addEventListener("visibilitychange", () => { if (!document.hidden) connect(); });
    connect();
  }
  // hq-levels.js (levelsUrl) loads after this file; every deferred script has run by DOMContentLoaded
  if (typeof document !== "undefined" && document.addEventListener) document.addEventListener("DOMContentLoaded", start);

  globalThis.HQ_THEME = { apply, onMessage, valid, mix, rules, themeUrl, start, link: L, STYLE_ID, RETRY_MS };
})();
