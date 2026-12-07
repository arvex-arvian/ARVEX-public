/* The "lifelike" face design's drawing: particles, lighting and bloom (moved out of face-lifelike.js, #1780).
 * face-lifelike.js mixes it into its class with its own TOKENS and particle surface. Needs web/head.js.
 */
(function () {
  "use strict";

  const H = window.ArvexHead;
  const { smooth, gauss, lerp } = H;

  window.ArvexLifelikeDraw = (TOKENS, getSurface) => ({
    draw() {
      const { ctx, w, h, unit, cx, cy, color } = this;
      const t = this.time, S = getSurface(), L = TOKENS.light;
      const motion = this.reducedMotion ? 0 : 1;
      const speech = this.smoothSpeech, mic = this.smoothMic;
      // Pick a mouth shape, with a margin so a level near a step doesn't make the lips flicker.
      const want = speech < 0.25 ? 0 : speech < 0.6 ? 1 : 2, held = this.mouth || 0;
      if (want !== held && Math.abs(speech - (want > held ? [0.25, 0.6][held] : [0.25, 0.6][want])) > 0.05) this.mouth = want;
      const shape = S.shapes[this.mouth || 0];
      const yaw = motion * TOKENS.turn * Math.sin(t * 0.35), cs = Math.cos(yaw), sn = Math.sin(yaw);
      const blink = motion && (t % TOKENS.blinkEvery) < 0.14;
      const thinking = this.state === "thinking" ? 1 : 0;
      const ripple = ((t * 0.6) % 1) * 1.2;
      const band = (t * 0.5) % 1.9;
      const gather = smooth(0, 1, this.intro);
      const d = this.image.data, iris = this.theme.live.iris;  // themed (#1239)
      d.fill(0);
      const stride = this.stride;
      for (let i = 0; i < S.n; i += stride) {
        const x = S.x[i], y = S.y[i], z = shape.z[i];
        const nx = shape.nx[i] * cs + shape.nz[i] * sn, nz = -shape.nx[i] * sn + shape.nz[i] * cs, ny = shape.ny[i];
        if (nz < -0.05) continue;
        const lam = Math.max(0, nx * L[0] + ny * L[1] + nz * L[2]);
        const rim = Math.pow(1 - Math.max(0, nz), 2.2);
        let b = (0.05 + 1.05 * Math.pow(lam, 1.4) + 0.8 * rim) * (0.6 + 0.4 * S.r[i]) * stride;
        let r = color[0], g = color[1], bl = color[2];
        if (S.head[i]) {
          // Eyes: a glowing iris round a dark pupil.
          const er = Math.hypot(Math.abs(x) - 0.115, (y + 0.028) * 1.15);
          if (!blink && er < 0.017) {
            b = er < 0.0065 ? 0.1 : 1.1 + 0.6 * (1 - er / 0.017);
            if (er >= 0.0065) [r, g, bl] = iris;
          }
          b += 0.45 * speech * gauss(x, 0.05) * gauss(y - 0.262, 0.012);
        } else {
          b *= 0.75 * (1 - smooth(0.6, 1.25, y));
        }
        if (thinking) {
          const warm = gauss(((y + 0.6 - band) % 1.9 + 1.9) % 1.9 - 0.6, 0.06);
          b = b * (1 - 0.4 * warm) + 0.5 * warm;
          r = lerp(r, 255, warm); g = lerp(g, 230, warm); bl = lerp(bl, 160, warm);
        }
        if (mic > 0) b += 0.6 * mic * gauss(Math.hypot(x, y) - ripple, 0.04);
        b *= this.bright * (0.15 + 0.85 * gather);
        // On load the particles fly in from a scatter around the head.
        const spread = (1 - gather) * (0.4 + S.r[i]);
        const X = x * cs + z * sn + spread * Math.cos(S.r[i] * 40), Z = -x * sn + z * cs;
        const Y = y + spread * Math.sin(S.r[i] * 40);
        const sx = (cx + X * unit * (1 + Z * 0.15)) | 0, sy = (cy + Y * unit * (1 + Z * 0.15)) | 0;
        if (sx < 1 || sy < 1 || sx >= w - 1 || sy >= h - 1) continue;
        const p = (sy * w + sx) * 4;
        // A plus-shaped splat: bright centre, dimmer neighbours.
        for (let s = 0; s < 5; s++) {
          const o = s === 0 ? 0 : s === 1 ? 4 : s === 2 ? -4 : s === 3 ? w * 4 : -w * 4;
          const f = s === 0 ? b : b * 0.35;
          d[p + o] = Math.min(255, d[p + o] + r * f);
          d[p + o + 1] = Math.min(255, d[p + o + 1] + g * f);
          d[p + o + 2] = Math.min(255, d[p + o + 2] + bl * f);
          d[p + o + 3] = 255;
        }
      }

      ctx.globalCompositeOperation = "source-over";
      ctx.globalAlpha = 1;
      ctx.fillStyle = this.background;
      ctx.fillRect(0, 0, w, h);
      this.layerCtx.putImageData(this.image, 0, 0);
      ctx.globalCompositeOperation = "lighter";
      ctx.drawImage(this.layer, 0, 0);
      // Bloom: blur a quarter-size copy and lay it over the top twice.
      const gctx = this.glowCtx;
      gctx.clearRect(0, 0, this.glow.width, this.glow.height);
      gctx.drawImage(this.layer, 0, 0, this.glow.width, this.glow.height);
      ctx.save();
      ctx.filter = "blur(3px)";
      ctx.globalAlpha = 0.8;
      ctx.drawImage(this.glow, 0, 0, w, h);
      ctx.filter = "blur(8px)";
      ctx.globalAlpha = 0.5;
      ctx.drawImage(this.glow, 0, 0, w, h);
      ctx.restore();
      ctx.globalCompositeOperation = "source-over";
    },
  });
})();
