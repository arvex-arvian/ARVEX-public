/* The contour face's core glow, neck lightning, chest node, bloom and status label
 * (moved out of face.js, #1715).
 */
(function () {
  "use strict";

  const F = window.ArvexContour;
  const { TOKENS, rgb, NODE_Y, NODE_SPARKS, NODE_DOT } = F;

  class FaceGlow {
    drawCoreGlow(t, fill) {
      const { ctx, v } = this;
      const C = TOKENS.core;
      const pulse = 1 + 0.08 * Math.sin(t * 2.2) + 0.4 * this.smoothSpeech;
      const px = this.X(C.x), py = this.Y(C.y);
      const r = this.unit * C.radius * 1.05 * pulse;
      // A wide, flat glow: the reference's hot band runs across the face.
      ctx.save();
      ctx.translate(px, py);
      ctx.scale(1.2, 0.75);
      const g = ctx.createRadialGradient(0, 0, 0, 0, 0, r);
      const a = v.core * fill;
      g.addColorStop(0, rgb(TOKENS.coreHot, 0.85 * a));
      g.addColorStop(0.18, rgb(TOKENS.coreHot, 0.5 * a));
      g.addColorStop(0.5, rgb(TOKENS.coreColor, 0.34 * a));
      g.addColorStop(1, rgb(TOKENS.coreColor, 0));
      ctx.globalAlpha = 1;
      ctx.fillStyle = g;
      ctx.fillRect(-r, -r, r * 2, r * 2);
      ctx.restore();
    }

    drawVeins(fill) {
      const { ctx, v } = this;
      const a = v.veins * fill;
      if (a < 0.02) return;
      ctx.lineJoin = "round";
      const pass = (width, alpha, color) => {
        ctx.lineWidth = width;
        ctx.strokeStyle = rgb(color, alpha * a);
        ctx.beginPath();
        for (const pts of this.veins) {
          // Smooth curves through the midpoints, so the bolts flow like the reference's.
          ctx.moveTo(this.X(pts[0][0]), this.Y(pts[0][1]));
          for (let k = 1; k < pts.length - 1; k++) {
            const mx = (pts[k][0] + pts[k + 1][0]) / 2, my = (pts[k][1] + pts[k + 1][1]) / 2;
            ctx.quadraticCurveTo(this.X(pts[k][0]), this.Y(pts[k][1]), this.X(mx), this.Y(my));
          }
          const last = pts[pts.length - 1];
          ctx.lineTo(this.X(last[0]), this.Y(last[1]));
        }
        ctx.stroke();
      };
      pass(this.unit * 0.045, 0.08, TOKENS.vein);
      pass(this.unit * 0.016, 0.3, TOKENS.vein);
      pass(Math.max(1.2, this.unit * 0.005), 0.85, [255, 215, 120]);
    }

    /** The sparkling blue cluster at the bottom of the veins. */
    drawNode(t, fill) {
      const { ctx, v } = this;
      const px = this.X(0), py = this.Y(NODE_Y);
      const r = this.unit * (0.1 + 0.01 * Math.sin(t * 3) + 0.03 * this.smoothSpeech);
      const g = ctx.createRadialGradient(px, py, 0, px, py, r * 1.6);
      g.addColorStop(0, rgb([80, 190, 255], 0.75 * fill * v.bright));
      g.addColorStop(1, rgb(v.color, 0));
      ctx.fillStyle = g;
      ctx.fillRect(px - r * 1.6, py - r * 1.6, r * 3.2, r * 3.2);
      ctx.fillStyle = rgb([110, 200, 255], 1);
      const sz = Math.max(2, this.unit * 0.006);
      const pts = this.pts, dpr = this.dpr;
      for (let k = 0; k < NODE_SPARKS.length; k++) {
        // Scattered, not a pattern: a cheap hash per sparkle, worked out once (NODE_SPARKS).
        const sp = NODE_SPARKS[k];
        const a = sp.angle + t * sp.speed;
        const rr = r * sp.radius;
        const alpha = fill * (0.35 + 0.65 * Math.abs(Math.sin(t * 4 + k)));
        const x = px + Math.cos(a) * rr, y = py + Math.sin(a) * rr * 0.9;
        if (pts) { pts.add(x * dpr, y * dpr, sz * dpr, NODE_DOT, alpha); continue; }
        ctx.globalAlpha = alpha;
        ctx.fillRect(x - sz / 2, y - sz / 2, sz, sz);
      }
      ctx.globalAlpha = 1;
    }

    /** A cheap glow: shrink the frame, then lay it back over itself, soft and enlarged. */
    bloom() {
      if (TOKENS.bloom <= 0 || this.noBloom || !this.canvas.width || !this.canvas.height) return;
      const { canvas, ctx } = this;
      if (!this._b1) {
        this._b1 = document.createElement("canvas");
        this._b2 = document.createElement("canvas");
      }
      const b1 = this._b1, b2 = this._b2;
      const w1 = Math.max(1, Math.ceil(canvas.width / 4)), h1 = Math.max(1, Math.ceil(canvas.height / 4));
      const w2 = Math.max(1, Math.ceil(w1 / 2)), h2 = Math.max(1, Math.ceil(h1 / 2));
      if (b1.width !== w1 || b1.height !== h1) { b1.width = w1; b1.height = h1; b2.width = w2; b2.height = h2; }
      const c1 = b1.getContext("2d"), c2 = b2.getContext("2d");
      c1.globalCompositeOperation = "copy"; c1.drawImage(canvas, 0, 0, w1, h1);
      c2.globalCompositeOperation = "copy"; c2.drawImage(b1, 0, 0, w2, h2);
      ctx.save();
      ctx.setTransform(1, 0, 0, 1, 0, 0);
      ctx.imageSmoothingEnabled = true;
      ctx.globalCompositeOperation = "lighter";
      ctx.globalAlpha = TOKENS.bloom * 0.6;
      ctx.drawImage(b1, 0, 0, canvas.width, canvas.height);
      ctx.globalAlpha = TOKENS.bloom;
      ctx.drawImage(b2, 0, 0, canvas.width, canvas.height);
      ctx.restore();
    }

    /** Small "STATUS: LISTENING" label up and to the right of the head, as in the reference. */
    drawStatus(fill) {
      const { ctx, v } = this;
      const size = Math.max(9, Math.round(this.unit * 0.026));
      ctx.font = `700 ${size}px "Cascadia Mono", Consolas, ui-monospace, monospace`;
      ctx.textAlign = "left";
      ctx.textBaseline = "middle";
      ctx.fillStyle = rgb(v.color, fill);
      const text = `STATUS: ${this.state.toUpperCase()}`;
      const width = ctx.measureText(text).width;
      // Beside the head when there's room; on narrow screens, against the right edge, clear of the plume.
      const fits = this.X(0.66) + width + 16 <= this.w;
      const x = fits ? this.X(0.66) : this.w - width - 12;
      ctx.fillText(text, x, this.Y(fits ? -0.33 : -0.62));
    }
  }

  F.parts.push(FaceGlow);
})();
