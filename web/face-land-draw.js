/* The contour face's mountains and the swirl-in, drawn each frame (moved out of face.js, #1715). */
(function () {
  "use strict";

  const F = window.ArvexContour;
  const { TOKENS, clamp, smooth, lerp, rgb, TAU, insideFigure, ridge, BLUE, GOLD, BIG, SWIRL } = F;

  class FaceLandDraw {
    /** Blue particle mountains rising on both sides at shoulder height, with gold lightning, drifting slowly outward. */
    drawLandscape(t, fill) {
      const { ctx, w, h, land, v } = this;
      const L = TOKENS.landscape;
      const intro = this.intro;
      // In a scene the particles stay bright while they gather; only the glow and lightning fade in.
      const strength = L.brightness * v.land * (this.scene ? smooth(0, 0.08, intro) : fill);
      if (strength < 0.01) return;
      const inner = this.scene ? 0 : 0.3;
      const glow = this.scene ? fill : 1;
      const outer = Math.max(1.2, (w / 2) / this.unit + 0.05);
      const span = outer - inner;
      const passes = [[], [], [], [], [], [], [], []];
      const xs = this._lx || (this._lx = new Float32Array(land.n));
      const ys = this._ly || (this._ly = new Float32Array(land.n));
      const drift = t * L.drift;
      // A soft blue mass under the ridges, so the ranges read as solid glowing mountains.
      for (const side of [-1, 1]) {
        for (let layer = 0; layer < 3; layer++) {
          ctx.beginPath();
          ctx.moveTo(this.X(side * inner), this.Y(1.6));
          for (let k = 0; k <= 60; k++) {
            const x = side * (inner + (k / 60) * span);
            ctx.lineTo(this.X(x), this.Y(ridge(x, layer)));
          }
          ctx.lineTo(this.X(side * outer), this.Y(1.6));
          ctx.closePath();
          const top = this.Y(0.05 + layer * 0.075), bottom = this.Y(1.2);
          const g = ctx.createLinearGradient(0, top, 0, bottom);
          g.addColorStop(0, rgb(L.blue, 0.05 * strength * glow));
          g.addColorStop(0.35, rgb(L.blue, 0.025 * strength * glow));
          g.addColorStop(1, rgb(L.blue, 0));
          ctx.fillStyle = g;
          ctx.fill();
        }
      }
      const step = this.lite ? 2 : 1;
      const pts = this.pts, dpr = this.dpr;
      const scale = Math.max(1, this.unit / 380);
      // The figure's black fill comes before the WebGL particles reach the canvas, so particles
      // behind the figure are dimmed here by the same amount the fill would have dimmed them.
      const behind = this.scene ? 0 : 1 - 0.95 * this.appear;
      // The twinkle, sin(t·1.4 + phase), from one sine and cosine of t·1.4 and each particle's own.
      const twS = Math.sin(t * 1.4), twC = Math.cos(t * 1.4);
      const ramp = inner + 0.25;  // particles nearer the figure than this fade out
      for (let i = 0; i < land.n; i += step) {
        let u = land.u[i] + drift * (1 + land.layer[i] * 0.3);
        u -= Math.floor(u);
        const x = land.side[i] * (inner + u * span);
        const d = land.depth[i];
        let y = ridge(x, land.layer[i]) + d;
        if (this.scene && intro < 1) {
          // Sand: each grain starts somewhere on the screen and settles onto its ridge.
          const delay = (land.phase[i] / TAU) * 0.55;
          const e = smooth(delay, delay + 0.4, intro);
          const from = -this.cy / this.unit + land.u[(i * 7919) % land.n] * (h / this.unit);
          y = lerp(from, y, e * e * (3 - 2 * e));
        }
        const sx = this.X(x), sy = this.Y(y);
        if (sx < -2 || sx > w + 2 || sy > h || sy < 0) continue;
        let a = strength * land.glow[i];
        if (!this.reducedMotion) a *= 0.65 + 0.35 * (twS * land.cosPhase[i] + twC * land.sinPhase[i]);
        if (!this.scene && u * span < 0.25) a *= smooth(inner, ramp, Math.abs(x));
        if (a < 0.05) continue;
        xs[i] = sx; ys[i] = sy;
        const bucket = Math.min(2, Math.floor(a * 3));
        if (pts) {
          // The same colours, sizes and alpha steps as the 2D passes below.
          const big = !land.gold[i] && land.big[i];
          let alpha = big ? 0.9 * strength : (bucket + 1) / 3;
          if (behind && insideFigure(x, y)) alpha *= behind;
          pts.add(sx * dpr, sy * dpr, (big ? 2.8 : land.gold[i] ? 1.8 : 1.6) * scale * dpr,
            land.gold[i] ? GOLD : big ? BIG : BLUE, alpha);
          continue;
        }
        passes[land.gold[i] ? 3 + bucket : land.big[i] ? 6 : bucket].push(i);
      }
      for (let p = 0; p < passes.length; p++) {
        const list = passes[p];
        if (!list.length) continue;
        const gold = p >= 3 && p < 6;
        ctx.fillStyle = rgb(gold ? L.gold : p === 6 ? [150, 215, 255] : L.blue, 1);
        ctx.globalAlpha = p === 6 ? 0.9 * strength : ((p % 3) + 1) / 3;
        const sz = (p === 6 ? 2.8 : gold ? 1.8 : 1.6) * scale;
        for (const i of list) ctx.fillRect(xs[i] - sz / 2, ys[i] - sz / 2, sz, sz);
      }
      // Gold lightning threads, flickering, drifting with the mountains.
      ctx.lineJoin = "round";
      ctx.strokeStyle = rgb(L.gold, 1);
      for (const th of land.threads) {
        const shift = (drift * 1.3 * span) % span;
        const flick = this.reducedMotion ? 0.8 : 0.55 + 0.45 * Math.abs(Math.sin(t * 2.3 + th.phase));
        ctx.beginPath();
        let pen = false, prev = -Infinity;
        for (const [x0, y] of th.pts) {
          let ax = x0 + shift;
          if (ax > outer) ax -= span;
          // Lift the pen where the thread wraps from the outer edge back to the inside, and near the figure.
          if (ax < prev || ax < inner + 0.15) pen = false;
          prev = ax;
          if (ax < inner + 0.15) continue;
          const x = th.side * ax;
          const px = this.X(x), py = this.Y(y + 0.01 * Math.sin(t * 3 + x * 9 + th.phase));
          pen ? ctx.lineTo(px, py) : ctx.moveTo(px, py);
          pen = true;
        }
        ctx.lineWidth = this.unit * 0.01;
        ctx.globalAlpha = 0.16 * strength * flick * glow;
        ctx.stroke();
        ctx.lineWidth = Math.max(1, this.unit * 0.0025);
        ctx.setLineDash([2, 3]);
        ctx.globalAlpha = Math.min(1, 1.1 * strength * flick * glow);
        ctx.stroke();
        ctx.setLineDash([]);
      }
      ctx.globalAlpha = 1;
    }

    /** The swirl-in: particles stream out of a point of light and land on the outline. */
    drawSwirl(intro) {
      const { ctx, v } = this;
      const [ex, ey] = this.emitter || TOKENS.emitter;
      const { head, body } = this.outline;
      ctx.fillStyle = rgb([170, 230, 255], 1);
      for (const p of this.swirl) {
        const e = clamp((intro - p.delay * 0.5) / 0.4, 0, 1);
        const g = e * e * (3 - 2 * e);
        const src = p.k % 3 === 0 ? body : head;
        const [tx0, ty] = src[Math.floor(p.s * (src.length - 1))];
        const tx = tx0 * p.side;
        // Curve out and around on the way in.
        const bend = Math.sin(g * Math.PI) * (0.9 + p.r * 0.6);
        const x = lerp(ex, tx, g) + Math.cos(p.r * TAU) * 0.04 * (1 - g);
        const y = lerp(ey, ty, g) - bend;
        const alpha = (e < 1 ? 0.9 : Math.max(0, 1 - (intro - 0.9) * 10)) * (1 - smooth(0.85, 1, intro));
        if (this.pts) { this.pts.add(this.X(x) * this.dpr, this.Y(y) * this.dpr, 2.4 * this.dpr, SWIRL, alpha); continue; }
        ctx.globalAlpha = alpha;
        ctx.fillRect(this.X(x) - 1.2, this.Y(y) - 1.2, 2.4, 2.4);
      }
      // The point of light itself. When the sand flows in, its own glowing head is the light, so
      // a second one here would look like a new stream starting.
      if (this.emitter === TOKENS.sandEmitter) return;
      const fade = 1 - smooth(0.5, 0.9, intro);
      const px = this.X(ex), py = this.Y(ey), r = this.unit * 0.12;
      const gr = ctx.createRadialGradient(px, py, 0, px, py, r);
      gr.addColorStop(0, rgb([230, 250, 255], 0.9 * fade));
      gr.addColorStop(0.3, rgb(v.color, 0.45 * fade));
      gr.addColorStop(1, rgb(v.color, 0));
      ctx.globalAlpha = 1;
      ctx.fillStyle = gr;
      ctx.fillRect(px - r, py - r, r * 2, r * 2);
    }
  }

  F.parts.push(FaceLandDraw);
})();
