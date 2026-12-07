/* The contour face's silhouette: head, face relief, neck and shoulders (moved out of face.js, #1715). */
(function () {
  "use strict";

  const F = window.ArvexContour;
  const { gauss, smooth, lerp } = F;

  // ---- the silhouette ---------------------------------------------------------
  // Half widths of the head, measured from the reference frame: a round crown,
  // cheeks that stay wide past the middle, and a broad rounded chin.
  const HEAD = [
    [-0.5, 0], [-0.49, 0.07], [-0.475, 0.113], [-0.445, 0.166], [-0.41, 0.21], [-0.373, 0.255],
    [-0.337, 0.283], [-0.3, 0.304], [-0.25, 0.322], [-0.19, 0.338], [-0.12, 0.35], [-0.05, 0.358],
    [0.03, 0.366], [0.09, 0.37], [0.15, 0.363], [0.2, 0.344], [0.25, 0.323], [0.3, 0.3],
    [0.35, 0.272], [0.4, 0.235], [0.44, 0.195], [0.47, 0.147], [0.49, 0.088], [0.5, 0],
  ];
  const HEAD_TOP = HEAD[0][0], CHIN = HEAD[HEAD.length - 1][0];
  const NECK_W = 0.24, BOTTOM = 4;
  const NODE_Y = 1.2;

  /** Half width of the head at height y: the measured profile, smoothly interpolated, with small ears. */
  function headHalf(y) {
    if (y <= HEAD_TOP || y >= CHIN) return 0;
    let i = 0;
    while (HEAD[i + 1][0] < y) i++;
    const p0 = HEAD[Math.max(0, i - 1)][1], p1 = HEAD[i][1], p2 = HEAD[i + 1][1], p3 = HEAD[Math.min(HEAD.length - 1, i + 2)][1];
    const t = (y - HEAD[i][0]) / (HEAD[i + 1][0] - HEAD[i][0]);
    // Catmull-Rom through the measured points.
    const w = 0.5 * (2 * p1 + (-p0 + p2) * t + (2 * p0 - 5 * p1 + 4 * p2 - p3) * t * t + (-p0 + 3 * p1 - 3 * p2 + p3) * t * t * t);
    // Ears: a small notch with a nub just below it.
    return Math.max(0, w - 0.013 * gauss(y + 0.06, 0.017) + 0.007 * gauss(y + 0.025, 0.014));
  }

  /** The shape of a real face under the contour lines, in head units: how far the
   * surface at (x, y) stands out from a flat head. Brows, eye sockets, nose,
   * cheekbones, lips and chin are soft bumps and dents; mouth (0 shut, 1 open)
   * drops the lower lip and chin so the lips move while ARVEX speaks.
   */
  function faceRelief(x, y, mouth) {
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
    // Fade out toward the outline so the edge of the head stays a clean curve.
    return r * smooth(0.04, 0.2, headHalf(y) - ax + 0.12);
  }

  /** Half width of the neck and shoulders at height y: a short neck that flares into sloping shoulders. */
  function bodyHalf(y) {
    const flare = 0.66 / (1 + Math.exp(-(y - 0.8) / 0.055));
    const arm = 0.011 * Math.log(1 + Math.exp((y - 1.0) / 0.05));
    return NECK_W + flare + arm;
  }

  /** Half width of the whole silhouette: the head blends into the neck at the cheeks. */
  function figureHalf(y) {
    const a = headHalf(y), b = bodyHalf(y), k = 0.015;
    if (y < 0.2) return a;
    const m = Math.max(a, b);
    return m + k * Math.log(Math.exp((a - m) / k) + Math.exp((b - m) / k));
  }

  // figureHalf by height, looked up per particle: which landscape particles sit behind the figure.
  const FIG_STEPS = 1800;
  const FIG = Float32Array.from({ length: FIG_STEPS + 1 }, (_, k) => figureHalf(lerp(HEAD_TOP, BOTTOM, k / FIG_STEPS)));
  const insideFigure = (x, y) =>
    y > HEAD_TOP && y < BOTTOM && Math.abs(x) < FIG[Math.round(((y - HEAD_TOP) / (BOTTOM - HEAD_TOP)) * FIG_STEPS)];

  /** The right half of the outline, top of the head to the bottom of the screen, as [x, y] points. */
  function buildOutline() {
    const all = [];
    for (let k = 0; k <= 120; k++) { const y = lerp(HEAD_TOP, 0.42, k / 120); all.push([figureHalf(y), y]); }
    for (let k = 1; k <= 160; k++) { const y = lerp(0.42, BOTTOM, Math.pow(k / 160, 2.2)); all.push([figureHalf(y), y]); }
    const chin = [];
    for (let k = 0; k <= 40; k++) { const y = lerp(0.3, CHIN, k / 40); chin.push([headHalf(y), y]); }
    return { all, chin, head: all.slice(0, 121), body: all.slice(121, 220) };
  }

  Object.assign(F, { HEAD_TOP, CHIN, NECK_W, NODE_Y, headHalf, faceRelief, bodyHalf, insideFigure, buildOutline });
})();
