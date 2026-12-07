/* The contour face's particle mountains, and the particle colours (moved out of face.js, #1715). */
(function () {
  "use strict";

  const F = window.ArvexContour;
  const { TOKENS, clamp, smooth, TAU, unit, rand } = F;

  /** Blue particle mountains on both sides, with gold lightning in their lower slopes. */
  function buildLandscape(count) {
    const l = { n: count, u: new Float32Array(count), side: new Int8Array(count), layer: new Uint8Array(count),
      depth: new Float32Array(count), big: new Uint8Array(count), gold: new Uint8Array(count), phase: new Float32Array(count) };
    for (let i = 0; i < count; i++) {
      l.u[i] = rand();
      l.side[i] = rand() < 0.5 ? -1 : 1;
      l.layer[i] = Math.floor(rand() * 5);
      l.depth[i] = -Math.log(1 - rand() * 0.995) * (rand() < 0.6 ? 0.025 : 0.12);
      l.big[i] = rand() < 0.035 ? 1 : 0;
      l.gold[i] = l.depth[i] > 0.1 && rand() < 0.14 ? 1 : 0;
      l.phase[i] = rand() * TAU;
    }
    // Brightest along the ridge, dimmer down the slopes and for the back layers.
    l.glow = Float32Array.from(l.depth, (d, i) => (0.6 + 1.4 * Math.exp(-d / 0.03)) * (1 - l.layer[i] * 0.1));
    // The twinkle's phase as sine and cosine, so a frame needs one sine for all of them, not one each.
    l.sinPhase = Float64Array.from(l.phase, Math.sin);
    l.cosPhase = Float64Array.from(l.phase, Math.cos);
    // Gold lightning threads rising outward through the lower slopes.
    l.threads = [];
    for (let k = 0; k < 16; k++) {
      const side = k % 2 ? 1 : -1;
      let x = 0.55 + rand() * 1.0, y = 0.55 + rand() * 0.45;
      const pts = [[x, y]];
      for (let s = 0; s < 16; s++) {
        x += 0.025 + rand() * 0.025;
        y += -0.01 + (rand() - 0.5) * 0.05;
        pts.push([x, y]);
      }
      l.threads.push({ side, pts, phase: rand() * TAU });
    }
    return l;
  }

  /** Top of a mountain range at x (signed, head units); higher further out, lower for the front layers. */
  function ridgeShape(x, layer) {
    const ax = Math.abs(x);
    const base = 0.36 - 0.26 * smooth(0.3, 1.7, ax) + layer * 0.075;
    return base + 0.03 * Math.sin(x * 3.7 + layer * 1.3) -
      0.17 * Math.pow(1 - Math.abs(Math.sin(x * 2.2 + layer * 1.9)), 4) -
      0.06 * Math.pow(1 - Math.abs(Math.sin(x * 5.3 + layer * 0.7)), 3);
  }

  // The ridges don't change, so they are looked up from a table instead of computed per particle per frame.
  const RIDGE_SPAN = 6, RIDGE_STEPS = 2400;
  const RIDGES = Array.from({ length: 5 }, (_, layer) => {
    const table = new Float32Array(RIDGE_STEPS + 1);
    for (let k = 0; k <= RIDGE_STEPS; k++) table[k] = ridgeShape(-RIDGE_SPAN + (2 * RIDGE_SPAN * k) / RIDGE_STEPS, layer);
    return table;
  });
  function ridge(x, layer) {
    const k = Math.round(((clamp(x, -RIDGE_SPAN, RIDGE_SPAN) + RIDGE_SPAN) / (2 * RIDGE_SPAN)) * RIDGE_STEPS);
    return RIDGES[layer][k];
  }

  // Particle colours for the WebGL layer (the 2D path uses the same ones through rgb()).
  const BLUE = unit(TOKENS.landscape.blue), GOLD = unit(TOKENS.landscape.gold), BIG = unit([150, 215, 255]);
  const SPARK = unit([110, 200, 255]), NODE_DOT = SPARK, SWIRL = unit([170, 230, 255]);

  Object.assign(F, { buildLandscape, ridge, BLUE, GOLD, BIG, SPARK, NODE_DOT, SWIRL });
})();
