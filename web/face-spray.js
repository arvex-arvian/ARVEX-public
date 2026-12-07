/* The contour face's window trail, spark spray and rings (moved out of face.js, #1715).
 * The trail itself is web/trail.js.
 */
(function () {
  "use strict";

  const F = window.ArvexContour;
  const { TOKENS, clamp, rgb, TAU, rand, QUALITY, SPARK, SWIRL } = F;

  class FaceSpray {
    /**
     * ARVEX moved a window (the `window_moved` message): play the trail from the old screen's side to the new
     * one's. It sits on top of the state and never changes it. A second move replaces the first.
     */
    windowMoved(msg) {
      if (this.scene || !this.canvas.width || !this.canvas.height) return;
      const T = TOKENS.trail, dpr = window.devicePixelRatio || 1;
      const here = { x: (window.screenX + window.innerWidth / 2) * dpr, y: (window.screenY + window.innerHeight / 2) * dpr };
      const core = { x: this.X(TOKENS.core.x), y: this.Y(TOKENS.core.y) };
      const planned = window.ArvexTrail.plan(msg, here, this.w, this.h, core, T);
      if (!planned) return;
      if (this.reducedMotion) {
        this.glow = { x: planned.end.x, y: planned.end.y, age: 0 };
        return;
      }
      const small = Math.min(this.w, this.h) < 600;
      const count = Math.max(1, Math.round(T.count * (QUALITY[this.quality].lite ? 0.5 : 1) * (small ? 0.6 : 1)));
      if (this.trail) { this.trail.replace(); this.oldTrail = this.trail; }
      this.trail = new window.ArvexTrail.Trail(T, planned, count, rand);
    }

    drawTrail() {
      const dt = this.rawDt, ctx = this.ctx;
      if (this.glow) {
        const T = TOKENS.trail.calm, g = this.glow;
        g.age += dt;
        const a = T.alpha * window.ArvexTrail.calmLevel(g.age, T.duration);
        if (g.age >= T.duration) this.glow = null;
        else if (a > 0.003) {
          const r = T.radius * this.unit, grad = ctx.createRadialGradient(g.x, g.y, 0, g.x, g.y, r);
          grad.addColorStop(0, rgb([110, 200, 255], a));
          grad.addColorStop(1, rgb([110, 200, 255], 0));
          ctx.fillStyle = grad;
          ctx.fillRect(g.x - r, g.y - r, 2 * r, 2 * r);
        }
      }
      for (const key of ["oldTrail", "trail"]) {
        const tr = this[key];
        if (!tr) continue;
        tr.step(dt);
        if (tr.done) { this[key] = null; continue; }
        tr.draw(this.trailAdd, this.pts ? this.dpr : 1, this.unit, Math.max(1, this.unit / 400), SWIRL, SPARK);
      }
    }

    drawSpray(fill) {
      const { ctx, v } = this;
      const a = v.spray * fill;
      if (a < 0.02) return;
      ctx.fillStyle = rgb([110, 200, 255], 1);
      const scale = Math.max(1, this.unit / 400);
      const step = this.lite ? 2 : 1;
      const pts = this.pts, dpr = this.dpr;
      for (let i = 0; i < this.spray.length; i += step) {
        const s = this.spray[i];
        const life = s.age / s.life;
        const alpha = a * Math.sin(Math.PI * clamp(life, 0, 1)) * 0.9;
        const sz = s.size * scale;
        if (pts) { pts.add(this.X(s.x) * dpr, this.Y(s.y) * dpr, sz * dpr, SPARK, alpha); continue; }
        ctx.globalAlpha = alpha;
        ctx.fillRect(this.X(s.x) - sz / 2, this.Y(s.y) - sz / 2, sz, sz);
      }
      ctx.globalAlpha = 1;
    }

    /** Thin dotted rings behind the head, plus ripples that run outward. */
    drawRings(t, fill) {
      const { ctx, v } = this;
      const R0 = TOKENS.rings;
      const cx = this.X(0), cy = this.Y(0);
      ctx.lineWidth = Math.max(1.2, this.unit * 0.004);
      ctx.setLineDash([2, 4]);
      for (let n = 0; n < R0.count; n++) {
        const r = this.unit * (R0.first + n * R0.gap + 0.006 * Math.sin(t * 1.1 + n));
        ctx.strokeStyle = rgb([90, 190, 255], (0.6 - n * 0.04) * v.rings * fill);
        ctx.lineDashOffset = -this.spinPhase * (6 + n * 2);
        ctx.beginPath();
        ctx.arc(cx, cy, r, 0, TAU);
        ctx.stroke();
      }
      ctx.setLineDash([]);
      const R = TOKENS.ripples;
      for (const rp of this.ripples) {
        const age = (t - rp.born) / R.life;
        const r = this.unit * (0.5 + (1 - Math.pow(1 - age, 2)) * 1.1);
        const fade = Math.pow(1 - age, 1.6) * rp.strength * fill;
        ctx.lineWidth = this.unit * 0.02;
        ctx.strokeStyle = rgb(v.color, 0.07 * fade);
        ctx.beginPath();
        ctx.arc(cx, cy, r, 0, TAU);
        ctx.stroke();
        ctx.lineWidth = 1.3;
        ctx.strokeStyle = rgb(v.color, 0.45 * fade);
        ctx.stroke();
      }
    }
  }

  F.parts.push(FaceSpray);
})();
