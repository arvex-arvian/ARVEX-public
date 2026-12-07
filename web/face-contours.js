/* The contour face's topographic lines and the haze around it (moved out of face.js, #1715). */
(function () {
  "use strict";

  const F = window.ArvexContour;
  const { TOKENS, clamp, smooth, lerp, rgb, HEAD_TOP, CHIN, MOUTH_STEPS } = F;

  class FaceContours {
    /** Topographic lines: the face (orange around the core, blue elsewhere), then the neck and chest. */
    drawContours(t, appear) {
      const { ctx, v } = this;
      if (appear <= 0) return;
      const speech = this.smoothSpeech, mic = this.smoothMic;
      const C = TOKENS.core;
      const corePulse = 1 + 0.06 * Math.sin(t * 2.2) + 0.35 * speech;
      // One radial gradient colours every face line: hot at the core, blue beyond it.
      const gx = this.X(C.x), gy = this.Y(C.y);
      // Wider than tall, like the reference's hot band across the face.
      const grad = ctx.createRadialGradient(0, 0, 0, 0, 0, this.unit * C.radius * corePulse);
      const coreA = v.core;
      const blue = [lerp(v.color[0], 150, 0.25), lerp(v.color[1], 215, 0.25), lerp(v.color[2], 255, 0.25)];
      grad.addColorStop(0, rgb(TOKENS.coreHot, coreA));
      grad.addColorStop(0.25, rgb(TOKENS.coreColor, coreA));
      grad.addColorStop(0.7, rgb([230, 110, 30], 0.75 * coreA));
      grad.addColorStop(1, rgb(blue, 0.7 * v.bright));
      ctx.strokeStyle = grad;
      ctx.lineWidth = Math.max(1, this.unit * 0.005);
      const amp = 0.004 * (0.6 + v.wave) + 0.009 * speech + 0.005 * mic;
      const flow = this.flowPhase;
      const filled = HEAD_TOP + (CHIN - HEAD_TOP) * appear;
      const mouth = clamp(speech * (this.layout === "tv" ? TOKENS.tv.mouthOpen : TOKENS.mouthOpen), 0, 1);
      ctx.beginPath();
      const m0 = Math.min(MOUTH_STEPS - 1, Math.floor(mouth * MOUTH_STEPS)), mf = mouth * MOUTH_STEPS - m0;
      for (const line of this.faceLines) {
        if (line.y0 > filled) break;
        const { y0, n, x: xs, y: ys, big, small, relief } = line;
        const r0 = m0 * n, r1 = r0 + n;
        for (let k = 0; k < n; k++) {
          const x = xs[k];
          // Lines ripple most around the core; the waves drift sideways.
          const wave = amp * (big[k] * Math.sin(x * 15 + flow + y0 * 11) + small[k] * Math.sin(x * 6 - flow * 0.7 + y0 * 5));
          // Lift the line where the face stands out, like a 3D scan of a real face.
          const lift = relief[r0 + k] + (relief[r1 + k] - relief[r0 + k]) * mf;
          const px = this.X(x), py = this.Y(ys[k] + wave - lift);
          k ? ctx.lineTo(px, py) : ctx.moveTo(px, py);
        }
      }
      ctx.save();
      ctx.translate(gx, gy);
      ctx.scale(1.12, 1);
      ctx.lineWidth /= 1.12;  // horizontal lines keep their thickness; this only thins the steep bits
      ctx.stroke();
      ctx.restore();

      // Neck and chest: a vertical gradient so the lines fade toward the bottom of the screen.
      const body = smooth(0.55, 1, appear);
      if (body <= 0) return;
      const bg = ctx.createLinearGradient(0, this.Y(0.4), 0, this.Y(2.2));
      bg.addColorStop(0, rgb(v.color, 0.75 * v.bright * body));
      bg.addColorStop(0.45, rgb(v.color, 0.6 * v.bright * body));
      bg.addColorStop(1, rgb(v.color, 0.25 * v.bright * body));
      ctx.strokeStyle = bg;
      ctx.lineWidth = Math.max(0.8, this.unit * 0.0032);
      ctx.beginPath();
      // Dotted, like the reference's streams of particles.
      const dot = Math.max(1, this.unit * 0.003);
      if (!this.lite) {
        ctx.setLineDash([dot, dot * 1.6]);
        ctx.lineDashOffset = -this.dashPhase * this.unit * 0.02;
      }
      const maxY = (this.h - this.cy) / this.unit + 0.03;  // nothing below the screen
      for (const [pts, sgn] of this.bodyStrokes) {
        for (let k = 0; k < pts.length; k++) {
          const [x, y] = pts[k];
          if (y > maxY) break;
          const wob = 0.004 * (0.5 + v.wave) * Math.sin(y * 14 - flow * 0.8 + x * 6);
          const px = this.X(sgn * (x + wob)), py = this.Y(y);
          k ? ctx.lineTo(px, py) : ctx.moveTo(px, py);
        }
      }
      ctx.stroke();
      ctx.setLineDash([]);
    }

    /** A faint blue haze around the head and shoulders, as the reference's glow lights up the screen. */
    drawHaze(fill) {
      const { ctx, v } = this;
      const px = this.X(0), py = this.Y(0.4), r = this.unit * 1.5;
      const g = ctx.createRadialGradient(px, py, 0, px, py, r);
      g.addColorStop(0, rgb(v.color, 0.07 * v.bright * fill));
      g.addColorStop(0.5, rgb(v.color, 0.03 * v.bright * fill));
      g.addColorStop(1, rgb(v.color, 0));
      ctx.fillStyle = g;
      ctx.fillRect(px - r, py - r, r * 2, r * 2);
    }
  }

  F.parts.push(FaceContours);
})();
