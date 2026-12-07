/* The contour face's face, neck and chest lines, worked out once (moved out of face.js, #1715). */
(function () {
  "use strict";

  const F = window.ArvexContour;
  const { TOKENS, gauss, smooth, HEAD_TOP, CHIN, NECK_W, headHalf, faceRelief, bodyHalf } = F;

  /** The face's contour lines: they follow the crown at the top and the chin at the bottom. */
  function buildFaceLines() {
    const lines = [];
    for (let y0 = HEAD_TOP + 0.014; y0 < CHIN - 0.012; y0 += TOKENS.lineGap) {
      const bend = y0 < 0 ? 2.0 * Math.pow(y0 / HEAD_TOP, 2) : -1.25 * Math.pow(y0 / CHIN, 2);
      let hw = headHalf(y0);
      for (let n = 0; n < 5; n++) hw = Math.max(0, headHalf(y0 + bend * hw * hw) - 0.013);
      if (hw > 0.02) lines.push(shapeFaceLine(y0, bend, hw));
    }
    return lines;
  }

  // The mouth opens in steps of 1/MOUTH_STEPS, and the relief is blended between the two nearest.
  const MOUTH_STEPS = 8;

  /**
   * Everything about a face line's points that doesn't change from frame to frame, worked out once:
   * where each point sits, how strongly it ripples, and the face's relief under it for each mouth
   * opening. Drawing a frame then only adds the moving waves.
   */
  function shapeFaceLine(y0, bend, hw) {
    const near = gauss(y0 - TOKENS.core.y, 0.17);
    const steps = Math.max(10, Math.round(hw * 90));
    const n = steps + 1;
    const line = { y0, bend, hw, n, x: new Float32Array(n), y: new Float32Array(n), big: new Float32Array(n),
      small: new Float32Array(n), relief: new Float32Array(n * (MOUTH_STEPS + 1)) };
    for (let k = 0; k < n; k++) {
      const x = -hw + (2 * hw * k) / steps;
      const y = y0 + bend * x * x;
      const edge = smooth(hw, hw * 0.75, Math.abs(x));
      line.x[k] = x;
      line.y[k] = y;
      line.big[k] = edge * (0.5 + 2.4 * near * gauss(x, 0.22));
      line.small[k] = edge * 0.5;
      for (let m = 0; m <= MOUTH_STEPS; m++) line.relief[m * n + k] = TOKENS.relief * faceRelief(x, y, m / MOUTH_STEPS);
    }
    return line;
  }

  // Nested arches over each side of the chest: centre and outer radius, in head units.
  const ARCH = { x: 0.5, y: 1.5, r: 0.62, stretch: 1.12 };
  const inArches = (x, y) => Math.hypot((Math.abs(x) - ARCH.x) / ARCH.stretch, y - ARCH.y) < ARCH.r;

  /** Neck and chest lines: a few sagging rows under the chin, a fountain of lines that flows down from the neck and spreads over the shoulders, and nested arches on each side of the chest. */
  function buildBodyLines() {
    const rows = [], fountain = [], arches = [];
    for (let y0 = CHIN + 0.02; y0 < 0.64; y0 += TOKENS.lineGap) {
      const hw = NECK_W - 0.02;
      const pts = [];
      for (let k = 0; k <= 24; k++) {
        const x = -hw + (2 * hw * k) / 24;
        pts.push([x, y0 + 0.05 * (1 - Math.pow(x / hw, 2))]);
      }
      rows.push(pts);
    }
    const N = 18;
    for (let i = 0; i < N; i++) {
      const f = 0.03 + (0.95 * i) / (N - 1);
      const pts = [];
      for (let y = 0.6; y <= 2.2; y += 0.02) {
        // Follow the shoulder flare, and stop where the chest arches begin.
        const x = f * (bodyHalf(y) - 0.03);
        if (inArches(x, y)) break;
        pts.push([x, y]);
      }
      if (pts.length > 2) fountain.push(pts);
    }
    for (let r = 0.06; r <= ARCH.r; r += 0.042) {
      // Each arch is split where it leaves the shoulders or reaches the middle of the chest.
      let pts = [];
      for (let k = 0; k <= 64; k++) {
        const a = Math.PI + (Math.PI * k) / 64;
        const x = ARCH.x + Math.cos(a) * r * ARCH.stretch, y = ARCH.y + Math.sin(a) * r;
        if (x > 0.03 && x < bodyHalf(y) - 0.035) pts.push([x, y]);
        else { if (pts.length > 2) arches.push(pts); pts = []; }
      }
      if (pts.length > 2) arches.push(pts);
    }
    return { rows, fountain, arches };
  }

  Object.assign(F, { MOUTH_STEPS, buildFaceLines, buildBodyLines });
})();
