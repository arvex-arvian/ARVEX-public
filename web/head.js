/* A sculpted human head, shared by the 3D face designs (lifelike, hologram,
 * jarvis). Same "head units" as web/face.js: 1 unit is the head's height,
 * (0, 0) is the middle of the head, y grows downward and z points at the viewer.
 */
(function () {
  "use strict";

  const clamp = (v, lo, hi) => (v < lo ? lo : v > hi ? hi : v);
  const smooth = (e0, e1, x) => { const t = clamp((x - e0) / (e1 - e0), 0, 1); return t * t * (3 - 2 * t); };
  const gauss = (d, w) => Math.exp(-(d * d) / (2 * w * w));
  const lerp = (a, b, t) => a + (b - a) * t;

  /** Half width of the head at height y: an egg that narrows to the jaw, with a dip at the temples. */
  function headHalf(y) {
    const e = 1 - ((y + 0.02) / 0.5) ** 2;
    if (e <= 0) return 0;
    return 0.355 * Math.sqrt(e) * (1 - 0.24 * smooth(0.02, 0.48, y)) - 0.012 * gauss(y + 0.03, 0.03);
  }

  /** Facial features only: brows, eyes, nose, cheeks, lips and chin. mouth: 0 shut to 1 open. */
  function relief(x, y, mouth) {
    const ax = Math.abs(x);
    const gap = 0.012 * mouth;
    let r = 0;
    r += 0.03 * gauss(y + 0.085, 0.028) * gauss(ax - 0.105, 0.075);                 // brow ridge
    r -= 0.05 * gauss(y + 0.03, 0.035) * gauss(ax - 0.115, 0.05);                   // eye sockets
    r += 0.026 * gauss(y + 0.028, 0.017) * gauss(ax - 0.115, 0.03);                 // eyeballs
    r -= 0.008 * gauss(y + 0.012, 0.004) * gauss(ax - 0.115, 0.03);                 // lower lid crease
    const ridge = smooth(-0.07, 0.15, y) * (1 - smooth(0.165, 0.2, y));
    r += 0.09 * ridge * gauss(x, 0.022 + 0.022 * smooth(-0.04, 0.18, y));           // nose bridge
    r += 0.045 * gauss(x, 0.032) * gauss(y - 0.168, 0.026);                         // nose tip
    r += 0.022 * gauss(ax - 0.042, 0.018) * gauss(y - 0.18, 0.017);                 // nostril wings
    r -= 0.012 * gauss(ax - 0.03, 0.01) * gauss(y - 0.195, 0.007);                  // nostrils
    r += 0.022 * gauss(ax - 0.19, 0.06) * gauss(y - 0.06, 0.05);                    // cheekbones
    r -= 0.012 * gauss(ax - 0.12, 0.05) * gauss(y - 0.21, 0.05);                    // cheek hollows
    r -= 0.012 * gauss(x, 0.022) * gauss(y - 0.218, 0.014);                         // philtrum
    r += 0.026 * gauss(x, 0.055) * gauss(y - 0.243, 0.013);                         // upper lip
    r += 0.03 * gauss(x, 0.05) * gauss(y - 0.278 - gap, 0.015);                     // lower lip
    r -= (0.016 + 0.05 * mouth) * gauss(x, 0.075 + 0.01 * mouth) * gauss(y - 0.26 - gap / 2, 0.005 + 0.012 * mouth); // mouth
    r -= 0.012 * gauss(x, 0.07) * gauss(y - 0.32 - gap, 0.016);                     // under the lip
    r += 0.032 * gauss(x, 0.075) * gauss(y - 0.37 - gap, 0.04);                     // chin
    return r;
  }

  /** Depth of the face at (x, y), or -1 outside the head. */
  function headDepth(x, y, mouth) {
    const w = headHalf(y);
    if (w <= 0 || Math.abs(x) >= w) return -1;
    const across = Math.sqrt(1 - (x / w) ** 2);
    const down = Math.pow(Math.max(0, 1 - ((y + 0.02) / 0.5) ** 2), 0.35);
    // A flat-ish front, so it reads as a face and not a ball.
    return 0.36 * Math.pow(across, 0.7) * down + relief(x, y, mouth) * smooth(0, 0.4, across);
  }

  /** Half width of the neck and shoulders. */
  function bodyHalf(y) {
    return 0.17 + 0.62 / (1 + Math.exp(-(y - 0.78) / 0.06));
  }

  /** Depth of the neck and shoulders at (x, y), or -1 outside them. */
  function bodyDepth(x, y) {
    const b = bodyHalf(y);
    if (y < 0.3 || Math.abs(x) >= b) return -1;
    return 0.24 * Math.sqrt(1 - (x / b) ** 2) * smooth(0.3, 0.45, y) - 0.03;
  }

  /** Depth of the whole bust (head in front of the neck), or -1 outside it. */
  function depth(x, y, mouth) {
    return Math.max(headDepth(x, y, mouth), bodyDepth(x, y));
  }

  /** The surface normal at (x, y), from the slope of the depth, as [nx, ny, nz]. */
  function normal(x, y, mouth, e) {
    e = e || 0.004;
    let zx = (depth(x + e, y, mouth) - depth(x - e, y, mouth)) / (2 * e);
    let zy = (depth(x, y + e, mouth) - depth(x, y - e, mouth)) / (2 * e);
    // At the silhouette one side is "outside" (-1): treat it as a steep edge.
    if (!isFinite(zx) || Math.abs(zx) > 8) zx = Math.sign(x) * 8;
    if (!isFinite(zy) || Math.abs(zy) > 8) zy = 0;
    const l = Math.hypot(zx, zy, 1);
    return [-zx / l, -zy / l, 1 / l];
  }

  // Colours and strengths per state, shared so every design reads the same at a glance.
  const STATES = {
    idle:      { color: [40, 130, 240],  bright: 0.6 },
    listening: { color: [80, 200, 255],  bright: 1.0 },
    thinking:  { color: [255, 170, 60],  bright: 0.9 },
    speaking:  { color: [70, 170, 255],  bright: 1.0 },
  };

  // While a confirmation card is open every design eases its colour 80% toward this orange (#49).
  const CONFIRM_TINT = { color: [255, 128, 40], mix: 0.8 };

  // Theme palettes (#1239): each design's own copy of the state colours, plus `extra` ({name: [colour, slot]}),
  // eased toward a palette's slots by window.ArvexPalette (web/face-tokens.js). STATES itself never changes.
  const STATE_SLOTS = { idle: "primary", listening: "listen", thinking: "think", speaking: "speak" };
  function themed(extra) {
    const base = {}, slots = Object.assign({}, STATE_SLOTS);
    for (const state of Object.keys(STATE_SLOTS)) base[state] = STATES[state].color;
    for (const [name, [colour, slot]] of Object.entries(extra)) { base[name] = colour; slots[name] = slot; }
    const live = Object.fromEntries(Object.entries(base).map(([name, c]) => [name, c.slice()]));
    return window.ArvexPalette.create(live, base, slots);
  }

  window.ArvexHead = { CONFIRM_TINT, themed, headHalf, relief, headDepth, bodyHalf, bodyDepth, depth, normal, STATES, clamp, smooth, gauss, lerp };
})();
