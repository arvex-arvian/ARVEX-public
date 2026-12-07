/* The contour face's design tokens and small helpers (moved out of face.js, #1715).
 * The other face-*.js parts and face.js share them through window.ArvexContour.
 */
(function () {
  "use strict";

  // Design tokens: everything that shapes the look lives here.
  const TOKENS = {
    background: [6, 13, 30],
    bloom: 0.45,                // strength of the soft glow over everything
    headSize: 0.49,             // head height as a fraction of the screen height
    centerY: 0.376,             // middle of the head, as a fraction of the screen height
    // The window trail (#1213): particles fly from the edge facing the old screen to the one facing the new
    // screen when ARVEX moves a window. Colours reuse SWIRL (head) and SPARK (ghosts). Keep duration in 0.6-1.2 s.
    trail: {
      count: 140,          // particles per trail (lite: half, small screens: x0.6)
      duration: 1.0,       // s, total
      fadeIn: 0.15,        // s
      fadeOut: 0.2,        // s, at the end point
      stagger: 0.35,       // s, spread of start times so it reads as a stream
      spread: 0.06,        // head units, sideways scatter around the path
      arc: 0.18,           // bow of the path, fraction of its length
      inset: 0.06,         // edge points kept this far inside the canvas
      ghosts: 2,           // fading dots behind each particle
      alpha: 0.9,
      replaceFade: 0.15,   // s, the old trail's fade when a new one starts
      calm: { alpha: 0.35, radius: 0.35, duration: 0.8 }, // prefers-reduced-motion: one soft glow at the end point
    },
    confirm: { color: [255, 128, 40], mix: 0.8 }, // eased toward while a confirmation card is open (#49)
    transition: 7,             // how fast state values ease (per second): about 95% done in 0.4 s
    intro: 4.2,                 // seconds for the swirl-in on load
    emitter: [-1.9, 1.0],       // where the swirl-in starts, in head units
    sandEmitter: [0, 0],        // where it starts when the sand from the other screens flows in: the middle of the head (face_emitter in arvex/screens.py copies this and resize())
    lineGap: 0.021,             // spacing of the contour lines in the face, in head units
    relief: 1.0,                // how far the face lines lift over the brows, nose, lips and chin (0 = flat)
    mouthOpen: 0.8,             // how wide the lips open at full voice (0 to 1)
    core: { x: 0, y: 0.15, radius: 0.3 }, // the orange core, in head units
    coreColor: [255, 120, 25],
    coreHot: [255, 215, 120],
    vein: [255, 205, 110],
    rings: { count: 9, first: 0.56, gap: 0.115 },
    spray: 3200,                // particles rising from the crown and shedding off the outline
    landscape: { points: 9000, blue: [30, 140, 255], gold: [255, 185, 80], brightness: 1.0, drift: 0.035 },
    ripples: { life: 2.6, idleEvery: 4.5, max: 6, peak: 0.45, gap: 0.35 }, // peak: voice level that sends a ripple; gap: seconds between them
    // spin: how fast the rings' dashes run. Speeds (flow, spin) ease like the rest and move a running
    // phase, so a state change never jumps the lines or the dashes (#1405).
    states: {
      //           outline colour       brightness  wave  flow  core  rings spray veins land  spin
      idle:      { color: [30, 120, 235],  bright: 0.55, wave: 0.4, flow: 0.25, core: 0.6,  rings: 0.45, spray: 0.4, veins: 0.6, land: 0.6, spin: 1 },
      listening: { color: [70, 195, 255],  bright: 1.0,  wave: 0.8, flow: 0.35, core: 0.95, rings: 1.0,  spray: 1.0, veins: 1.0, land: 1.0, spin: 1 },
      thinking:  { color: [255, 170, 60],  bright: 0.9,  wave: 1.0, flow: 1.6,  core: 1.0,  rings: 0.8,  spray: 0.7, veins: 1.0, land: 0.7, spin: 3 },
      speaking:  { color: [55, 160, 255],  bright: 1.0,  wave: 0.8, flow: 0.45, core: 1.0,  rings: 0.9,  spray: 0.85, veins: 1.0, land: 1.0, spin: 1 },
    },
    // The TV layout (#83): a dimmer idle and stronger listening and speaking, so the states read from the sofa.
    // Only what differs from `states` and `mouthOpen` above; thinking is as on the desk.
    tv: {
      mouthOpen: 1.0,
      states: { idle: { bright: 0.45, rings: 0.35 }, listening: { rings: 1.15 }, speaking: { core: 1.15 } },
    },
  };
  const TV_STATES = Object.fromEntries(Object.entries(TOKENS.states).map(
    ([name, s]) => [name, Object.assign({}, s, TOKENS.tv.states[name])]));

  const clamp = (v, lo, hi) => (v < lo ? lo : v > hi ? hi : v);
  const smooth = (e0, e1, x) => { const t = clamp((x - e0) / (e1 - e0), 0, 1); return t * t * (3 - 2 * t); };
  const lerp = (a, b, t) => a + (b - a) * t;
  const gauss = (d, w) => Math.exp(-(d * d) / (2 * w * w));
  const TAU = Math.PI * 2;
  const rgb = (c, a) => `rgba(${c[0] | 0},${c[1] | 0},${c[2] | 0},${a})`;
  const unit = (c) => [c[0] / 255, c[1] / 255, c[2] / 255];  // a colour for the WebGL particle layer

  // Deterministic random so the figure's layout is the same on every load.
  let seed = 1337;
  const rand = () => { seed = (seed * 1664525 + 1013904223) >>> 0; return seed / 4294967296; };

  // ---- theme palettes (#1239) ----------------------------------------------------------------------
  // A theme recolours a design's colour tokens toward the slots of a palette ({primary, listen, ...} as
  // [r, g, b], checked by web/app-theme.js); null is today's look. Shared with the 3D designs through
  // window.ArvexPalette, because this file loads first on every page that draws a face.
  // `live` holds the arrays the design draws with and is changed in place, so a frame allocates nothing.
  // `base` is today's look and is never changed, so "theme off" ends on exactly today's colours.
  function palette(live, base, slots) {
    const keys = Object.keys(live);
    const target = Object.assign({}, base);
    return {
      live,
      /** `p` null brings back `base`; `instant` skips the ease (reduced motion, a design shown mid-theme). */
      set(p, instant) {
        for (const key of keys) target[key] = (p && p[slots[key]]) || base[key];
        if (instant) this.step(1);
      },
      /** Eases every colour a step `k` (0 to 1) toward its target; true while any of them still moves. */
      step(k) {
        let moving = false;
        for (let i = 0; i < keys.length; i++) {
          const a = live[keys[i]], b = target[keys[i]];
          for (let c = 0; c < 3; c++) {
            if (a[c] === b[c]) continue;
            a[c] = Math.abs(b[c] - a[c]) < 0.05 ? b[c] : lerp(a[c], b[c], k);  // lands exactly, never just short
            moving = true;
          }
        }
        return moving;
      },
    };
  }
  window.ArvexPalette = { create: palette };

  // The contour's themed tokens and the palette slot each takes (ui-designer, #1239). Its trail and swirl keep
  // their own colours, and the confirm tint is never themed.
  // One contour face per page: its palette eases these shared module-level arrays in place.
  const THEMED = {
    idle: TOKENS.states.idle.color, listening: TOKENS.states.listening.color,
    thinking: TOKENS.states.thinking.color, speaking: TOKENS.states.speaking.color,
    core: TOKENS.coreColor, coreHot: TOKENS.coreHot, vein: TOKENS.vein,
    blue: TOKENS.landscape.blue, gold: TOKENS.landscape.gold, background: TOKENS.background,
  };
  const THEME_SLOTS = { idle: "primary", listening: "listen", thinking: "think", speaking: "speak", core: "core",
    coreHot: "glow", vein: "glow", blue: "primary", gold: "secondary", background: "background" };
  const THEME_BASE = Object.fromEntries(Object.entries(THEMED).map(([key, c]) => [key, Object.freeze(c.slice())]));

  // `parts`: classes whose methods face.js copies onto its Face class, as if they were written there.
  window.ArvexContour = { TOKENS, TV_STATES, THEMED, THEME_SLOTS, THEME_BASE, clamp, smooth, lerp, gauss, TAU, rgb, unit,
    rand, parts: [] };
})();
