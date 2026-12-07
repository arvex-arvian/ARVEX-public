/* Screen-look themes (#1239), for app.js: one palette recolours the face design and the page's accents.
 * A palette is {primary, secondary, listen, think, speak, core, glow, background}, each "#rrggbb" (the theme
 * message's `palette` in the solution-architect's design on #1239); null brings back today's look.
 */
(function () {
"use strict";

const SLOTS = ["primary", "secondary", "listen", "think", "speak", "core", "glow", "background"];
const HEX = /^#[0-9a-f]{6}$/;
// The page's accents and the slot each takes (ui-designer, #1239). --ink, --danger, the camera dot and the
// confirm colours are never themed, so text and warnings look the same in every theme.
const CSS_VARS = [["--accent", "primary"], ["--accent-listen", "listen"], ["--accent-think", "think"],
                  ["--accent-speak", "speak"], ["--bg", "background"]];

/** The palette as slot -> [r, g, b], or null when it isn't an object or any slot isn't "#rrggbb". */
function parse(palette) {
  if (!palette || typeof palette !== "object") return null;
  const rgb = {};
  for (const slot of SLOTS) {
    const hex = palette[slot];
    if (typeof hex !== "string" || !HEX.test(hex)) return null;
    rgb[slot] = [1, 3, 5].map((at) => parseInt(hex.slice(at, at + 2), 16));
  }
  return rgb;
}

function create({ body, face }) {
  /** Shows `palette`, or today's look for null. A palette that doesn't check out changes nothing and gives false. */
  function apply(palette) {
    if (palette === null) {
      for (const [name] of CSS_VARS) body.style.removeProperty(name);
      face.setPalette(null);
      return true;
    }
    const rgb = parse(palette);
    if (!rgb) {
      console.warn("ARVEX: ignoring a theme palette that isn't 8 #rrggbb colours");
      return false;
    }
    // On body, not :root, so they also beat the TV layout's own --accent-speak (web/layout.css).
    for (const [name, slot] of CSS_VARS) body.style.setProperty(name, palette[slot]);
    face.setPalette(rgb);
    return true;
  }

  return { apply };
}

(window.ArvexApp = window.ArvexApp || {}).theme = { create };
})();
