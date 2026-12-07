/* The "jarvis" face design's eyes, mouth, rings and shoulders (moved out of face-jarvis.js, #1780).
 * face-jarvis.js mixes them into its class with its own TOKENS. Needs web/head.js.
 */
(function () {
  "use strict";

  const H = window.ArvexHead;
  const { smooth } = H;
  const TAU = Math.PI * 2;

  window.ArvexJarvisDraw = (TOKENS) => ({
    /** Glowing eye slits, and a mouth that draws the voice as a wave. */
    drawFeatures(cs, sn, speech, t, motion) {
      const { ctx, unit, cx, cy } = this;
      const proj = (x, y) => {
        const z = Math.max(0, H.headDepth(x, y, 0)) + 0.01;
        return [cx + (x * cs + z * sn) * unit, cy + y * unit];
      };
      const c = this.state === "thinking" ? this.theme.live.eyeThinking : this.theme.live.eye;  // themed (#1239)
      const glow = `rgba(${c[0] | 0},${c[1] | 0},${c[2] | 0},${0.6 + 0.4 * this.bright})`;
      const stroke = (path, blur, width) => {
        ctx.save();
        ctx.strokeStyle = glow;
        ctx.lineWidth = width;
        ctx.shadowColor = glow;
        ctx.shadowBlur = blur;
        ctx.beginPath();
        path();
        ctx.stroke();
        ctx.stroke();
        ctx.restore();
      };
      const open = motion && (t % TOKENS.blinkEvery) < 0.12 ? 0.1 : 1;
      for (const side of [-1, 1]) {
        stroke(() => {
          for (let k = 0; k <= 20; k++) {
            const u = -1 + k / 10, [px, py] = proj(side * 0.115 + u * 0.04, -0.028 - 0.008 * open * (1 - u * u));
            k ? ctx.lineTo(px, py) : ctx.moveTo(px, py);
          }
          for (let k = 20; k >= 0; k--) {
            const u = -1 + k / 10, [px, py] = proj(side * 0.115 + u * 0.04, -0.028 + 0.006 * open * (1 - u * u));
            ctx.lineTo(px, py);
          }
        }, 18, 2);
      }
      stroke(() => {
        for (let k = 0; k <= 40; k++) {
          const u = -1 + k / 20, wave = 0.022 * speech * Math.sin(u * 14 + t * 20) * (1 - u * u);
          const [px, py] = proj(u * 0.06, 0.262 + wave);
          k ? ctx.lineTo(px, py) : ctx.moveTo(px, py);
        }
      }, 14, 1.6);
    },

    /** Spinning arcs, a dotted ring, and ticks that grow with the voice. */
    drawRings(col, t, motion, level) {
      const { ctx, unit, cx, cy, bright } = this;
      ctx.save();
      ctx.translate(cx, cy);
      const ring = (r, a0, a1, width, alpha, dash) => {
        ctx.strokeStyle = `rgba(${col},${alpha * bright})`;
        ctx.lineWidth = width;
        ctx.setLineDash(dash || []);
        ctx.beginPath();
        ctx.arc(0, 0, r * unit, a0, a1);
        ctx.stroke();
      };
      const spin = motion * t * (this.state === "thinking" ? 1.2 : 0.25);
      ring(0.66, spin, spin + 1.9, 2, 0.8);
      ring(0.66, spin + Math.PI, spin + Math.PI + 1.2, 2, 0.8);
      ring(0.72, 0, TAU, 1, 0.35, [2, 7]);
      ring(0.8, -spin * 0.6, -spin * 0.6 + 4.2, 1, 0.5, [18, 6]);
      ring(0.9, 0, TAU, 6, 0.1);
      ctx.setLineDash([]);
      ctx.strokeStyle = `rgba(${col},${0.6 * bright})`;
      ctx.lineWidth = 2;
      ctx.beginPath();
      for (let k = 0; k < 72; k++) {
        const a = (k / 72) * TAU, len = 0.02 + 0.06 * level * (0.5 + 0.5 * Math.sin(k * 1.7 + t * 9 * motion));
        ctx.moveTo(Math.cos(a) * 0.95 * unit, Math.sin(a) * 0.95 * unit);
        ctx.lineTo(Math.cos(a) * (0.95 + len) * unit, Math.sin(a) * (0.95 + len) * unit);
      }
      ctx.stroke();
      ctx.restore();
    },

    /** The neck and shoulders as a few clean lines. */
    drawShoulders(col, cs) {
      const { ctx, unit, cx, cy, h } = this;
      ctx.strokeStyle = `rgba(${col},${0.5 * this.bright})`;
      ctx.lineWidth = 1.2;
      const bottom = (h - cy) / unit;
      for (const side of [-1, 1]) {
        for (let k = 0; k < 6; k++) {
          ctx.beginPath();
          for (let n = 0, y = 0.36; y < bottom; n++, y += 0.02) {
            const x = side * (H.bodyHalf(y) - k * 0.06 * smooth(0.6, 1, y));
            const px = cx + x * unit * cs, py = cy + y * unit;
            n ? ctx.lineTo(px, py) : ctx.moveTo(px, py);
          }
          ctx.stroke();
        }
      }
    },
  });
})();
