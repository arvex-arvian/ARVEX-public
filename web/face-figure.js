/* The contour face's frame, drawn in order, and its neon outline (moved out of face.js, #1715). */
(function () {
  "use strict";

  const F = window.ArvexContour;
  const { TOKENS, smooth, rgb } = F;

  class FaceFigure {
    draw() {
      const { ctx, w, h } = this;
      const t = this.time;
      const intro = this.intro;
      ctx.globalCompositeOperation = "source-over";
      ctx.globalAlpha = 1;
      ctx.fillStyle = rgb(TOKENS.background, 1);  // a fresh frame each time: the bloom relies on it
      ctx.fillRect(0, 0, w, h);

      const appear = smooth(0.25, 0.75, intro);  // outline traced, lines filling in
      const fill = smooth(0.45, 1.0, intro);     // everything else

      // The particles collect in the WebGL layer and are laid over the canvas in one go below.
      this.pts = this.points && this.points.begin(this.canvas.width, this.canvas.height) ? this.points : null;
      this.appear = appear;
      ctx.globalCompositeOperation = "lighter";
      if (this.scene) {
        // Side screens: rings and mountains only, the mountains gathering like sand during the intro.
        this.drawRings(t, fill);
        this.drawLandscape(t, fill);
        if (this.pts) this.pts.drawOnto(ctx);
        this.bloom();
        ctx.globalAlpha = 1;
        ctx.globalCompositeOperation = "source-over";
        return;
      }
      this.drawHaze(fill);
      this.drawRings(t, fill);
      this.drawLandscape(t, fill);

      // Black out the inside of the figure so the rings and mountains sit behind it.
      ctx.globalCompositeOperation = "source-over";
      this.tracePath(1, true);
      ctx.fillStyle = rgb(TOKENS.background, 0.95 * appear);
      ctx.fill();

      ctx.globalCompositeOperation = "lighter";
      this.drawSpray(fill);
      this.drawTrail();
      this.drawCoreGlow(t, fill);
      this.drawContours(t, appear);
      this.drawOutline(appear);
      this.drawVeins(fill);
      this.drawNode(t, fill);
      if (intro < 1) this.drawSwirl(intro);
      // All the particles at once, after the figure's black fill: landscape particles behind the
      // figure were dimmed to match that fill as they were added.
      if (this.pts) this.pts.drawOnto(ctx);
      this.bloom();
      this.drawStatus(fill);
      ctx.globalAlpha = 1;
      ctx.globalCompositeOperation = "source-over";
    }

    /** The figure's outline and chin: from the crown down each side. `upTo` (0..1) draws only part, for the trace-in. With `forFill`, a closed shape to fill. */
    tracePath(upTo, forFill) {
      const { ctx } = this;
      const pts = this.outline.all;
      const n = Math.max(2, Math.round(pts.length * upTo));
      ctx.beginPath();
      if (forFill) {
        pts.forEach(([x, y], k) => (k ? ctx.lineTo(this.X(x), this.Y(y)) : ctx.moveTo(this.X(x), this.Y(y))));
        for (let k = pts.length - 1; k >= 0; k--) ctx.lineTo(this.X(-pts[k][0]), this.Y(pts[k][1]));
        ctx.closePath();
        return;
      }
      const maxY = (this.h - this.cy) / this.unit + 0.15;  // stop just below the screen
      for (const sgn of [1, -1]) {
        for (let k = 0; k < n; k++) {
          const [x, y] = pts[k];
          if (y > maxY) break;
          k ? ctx.lineTo(this.X(sgn * x), this.Y(y)) : ctx.moveTo(this.X(sgn * x), this.Y(y));
        }
      }
      // The chin, once the trace has passed the cheeks.
      if (upTo > 0.35) {
        const chin = this.outline.chin;
        const m = Math.max(2, Math.round(chin.length * smooth(0.35, 0.5, upTo)));
        for (const sgn of [1, -1]) {
          for (let k = 0; k < m; k++) { const [x, y] = chin[k]; k ? ctx.lineTo(this.X(sgn * x), this.Y(y)) : ctx.moveTo(this.X(sgn * x), this.Y(y)); }
        }
      }
    }

    drawOutline(appear) {
      const { ctx, v } = this;
      if (appear <= 0) return;
      const c = v.color;
      const b = v.bright * (1 + 0.25 * this.smoothMic + 0.2 * this.smoothSpeech);
      this.tracePath(appear);
      // A wide soft glow, mid glows, then a thick hot core line, like neon tube.
      ctx.lineJoin = "round";
      ctx.lineCap = "round";
      ctx.lineWidth = this.unit * 0.13; ctx.strokeStyle = rgb(c, 0.08 * b); ctx.stroke();
      ctx.lineWidth = this.unit * 0.07; ctx.strokeStyle = rgb(c, 0.2 * b); ctx.stroke();
      ctx.lineWidth = this.unit * 0.04; ctx.strokeStyle = rgb(c, 0.4 * b); ctx.stroke();
      ctx.lineWidth = this.unit * 0.02; ctx.strokeStyle = rgb(c, 0.55 * b); ctx.stroke();
      ctx.lineWidth = Math.max(1.2, this.unit * 0.008); ctx.strokeStyle = rgb([80, 215, 255], 0.6 * b); ctx.stroke();
    }
  }

  F.parts.push(FaceFigure);
})();
