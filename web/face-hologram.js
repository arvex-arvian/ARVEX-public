/* ARVEX face design "hologram": a smooth, shaded 3D head and shoulders, like a
 * sci-fi projection. Soft light from a slowly moving lamp, a bright rim round
 * the edges, scanlines, a scan band that sweeps down, and a faint flicker.
 * The mouth opens with ARVEX's voice. Needs web/head.js.
 */
(function () {
  "use strict";

  const H = window.ArvexHead;
  const { clamp, smooth, gauss, lerp } = H;

  const TOKENS = {
    headSize: 0.52,     // head height as a fraction of the screen height
    centerY: 0.4,       // middle of the head, as a fraction of the screen height
    pixel: 3,           // screen pixels per hologram pixel: the scanline size
    rim: [120, 200, 255],
    mouthOpen: 0.6,     // how far the mouth opens at full voice
    transition: 7,      // how fast colours ease between states (per second)
    intro: 1.6,         // seconds for the projection to power up on load
  };

  class HologramFace {
    constructor(canvas) {
      this.canvas = canvas;
      this.ctx = canvas.getContext("2d");
      this.reducedMotion = window.matchMedia && window.matchMedia("(prefers-reduced-motion: reduce)").matches;
      this.state = "idle";
      this.theme = H.themed({ rim: [TOKENS.rim, "glow"] });  // today's look until setPalette (#1239)
      this.color = H.STATES.idle.color.slice();
      this.bright = H.STATES.idle.bright;
      this.micLevel = this.speechLevel = this.smoothMic = this.smoothSpeech = 0;
      this.time = 0;
      this.intro = this.reducedMotion ? 1 : 0;
      this.last = performance.now();
      this.layer = document.createElement("canvas");
      this.onResize = () => this.resize();
      window.addEventListener("resize", this.onResize);
      this.resize();
      requestAnimationFrame((t) => this.frame(t));
    }

    setConfirming(on) { this.confirming = !!on; }
    setState(state) { if (state === 'notes') state = 'idle'; if (H.STATES[state]) this.state = state; }
    setMicLevel(level) { this.micLevel = clamp(level, 0, 1); }
    setSpeechLevel(level) { this.speechLevel = clamp(level, 0, 1); }
    setPalette(p, instant) { this.theme.set(p, instant || this.reducedMotion); }  // null: today's look
    replayIntro() { if (!this.reducedMotion) this.intro = 0; }
    destroy() { this.stopped = true; clearTimeout(this.rebuildTimer); window.removeEventListener("resize", this.onResize); }

    resize() {
      const dpr = Math.min(window.devicePixelRatio || 1, 2);
      this.w = Math.max(1, this.canvas.clientWidth);
      this.h = Math.max(1, this.canvas.clientHeight);
      this.canvas.width = Math.round(this.w * dpr);
      this.canvas.height = Math.round(this.h * dpr);
      this.ctx.setTransform(dpr, 0, 0, dpr, 0, 0);
      // Building the depth maps takes a while, so while the window is being dragged
      // or goes full screen, keep drawing the old ones and rebuild once it settles.
      clearTimeout(this.rebuildTimer);
      if (this.maps) this.rebuildTimer = setTimeout(() => this.rebuild(), 120);
      else this.rebuild();
    }

    rebuild() {
      if (this.stopped) return;
      this.unit = Math.min(this.h * TOKENS.headSize, this.w * 0.55);
      this.cx = this.w / 2;
      this.cy = this.h * TOKENS.centerY;
      // The hologram is drawn at low resolution, one row per scanline, then scaled up.
      const P = TOKENS.pixel;
      this.gw = Math.ceil(this.w / P);
      this.gh = Math.ceil(this.h / P);
      this.layer.width = this.gw;
      this.layer.height = this.gh;
      this.layerCtx = this.layer.getContext("2d");
      this.image = this.layerCtx.createImageData(this.gw, this.gh);
      const shut = this.buildMap(0, null);
      this.maps = [shut, this.buildMap(TOKENS.mouthOpen, shut)];
    }

    /** Depth and normals for every hologram pixel. With a base map, only the rows round the mouth are redone. */
    buildMap(mouth, base) {
      const { gw, gh, unit, cx, cy } = this, P = TOKENS.pixel;
      const z = base ? base.z.slice() : new Float32Array(gw * gh).fill(-1);
      const rows = [0, gh];
      if (base) { rows[0] = Math.max(0, Math.floor((cy + 0.18 * unit) / P)); rows[1] = Math.min(gh, Math.ceil((cy + 0.45 * unit) / P)); }
      for (let j = rows[0]; j < rows[1]; j++) {
        const y = (j * P - cy) / unit;
        for (let i = 0; i < gw; i++) z[j * gw + i] = H.depth((i * P - cx) / unit, y, mouth);
      }
      // Normals from the neighbouring depths; at the silhouette the slope is steep.
      const n = new Float32Array(gw * gh * 3);
      const step = (2 * P) / unit;
      for (let j = 1; j < gh - 1; j++) {
        for (let i = 1; i < gw - 1; i++) {
          const k = j * gw + i;
          if (z[k] < 0) continue;
          const zl = z[k - 1] < 0 ? z[k] - 0.05 : z[k - 1], zr = z[k + 1] < 0 ? z[k] - 0.05 : z[k + 1];
          const zu = z[k - gw] < 0 ? z[k] - 0.05 : z[k - gw], zd = z[k + gw] < 0 ? z[k] - 0.05 : z[k + gw];
          const zx = (zr - zl) / step, zy = (zd - zu) / step, l = Math.hypot(zx, zy, 1);
          n[k * 3] = -zx / l; n[k * 3 + 1] = -zy / l; n[k * 3 + 2] = 1 / l;
        }
      }
      return { z, n };
    }

    frame(now) {
      if (this.stopped) return;
      const dt = Math.min(0.05, (now - this.last) / 1000);
      this.last = now;
      this.time += dt;
      this.intro = Math.min(1, this.intro + dt / TOKENS.intro);
      const k = 1 - Math.exp(-TOKENS.transition * dt);
      const target = H.STATES[this.state];
      const tint = this.confirming ? H.CONFIRM_TINT : null;
      this.theme.step(k);
      const goal = this.theme.live[this.state];
      for (let i = 0; i < 3; i++) this.color[i] = lerp(this.color[i], tint ? lerp(goal[i], tint.color[i], tint.mix) : goal[i], k);
      this.bright = lerp(this.bright, target.bright, k);
      this.smoothMic = lerp(this.smoothMic, this.state === "listening" ? this.micLevel : 0, 1 - Math.exp(-18 * dt));
      this.smoothSpeech = lerp(this.smoothSpeech, this.state === "speaking" ? this.speechLevel : 0, 1 - Math.exp(-18 * dt));
      this.draw();
      requestAnimationFrame((t) => this.frame(t));
    }

    draw() {
      const { ctx, w, h, gw, gh, unit, cy, color } = this, P = TOKENS.pixel;
      const t = this.time, motion = this.reducedMotion ? 0 : 1;
      const speech = this.smoothSpeech, mic = this.smoothMic;
      // Open above 0.5 and shut below 0.35, so the lips don't flap at levels in between.
      this.open = this.open ? speech > 0.35 : speech > 0.5;
      const { z, n } = this.maps[this.open ? 1 : 0];
      const lamp = -0.6 + 0.25 * motion * Math.sin(t * 0.4);
      const L = [Math.sin(lamp) * 0.8, -0.45, Math.cos(lamp) * 0.8];
      const band = motion ? ((t * 0.18) % 1.4) - 0.2 : -1;
      const ripple = ((t * 0.5) % 1) * 1.1;
      const sweep = (t * 0.5) % 1.9;
      const thinking = this.state === "thinking";
      // Powering up: the projection fills in from the bottom.
      const top = lerp(1.4, -0.6, smooth(0, 1, this.intro));
      const rim = this.theme.live.rim, d = this.image.data;
      for (let j = 0; j < gh; j++) {
        const y = (j * P - cy) / unit;
        const scan = 0.72 + 0.28 * Math.sin(j * 1.9);
        const flicker = motion ? 0.92 + 0.08 * Math.random() : 1;
        const glitch = Math.abs(j / gh - band) < 0.004 ? 0.6 : 0;
        const fade = (1 - smooth(0.55, 1.15, y)) * (y > top ? 1 : 0);
        let extra = glitch;
        if (thinking) extra += 0.5 * gauss(((y + 0.6 - sweep) % 1.9 + 1.9) % 1.9 - 0.6, 0.05);
        for (let i = 0; i < gw; i++) {
          const k = j * gw + i, o = k * 4;
          if (z[k] < 0 || fade <= 0) { d[o + 3] = 0; continue; }
          const nx = n[k * 3], ny = n[k * 3 + 1], nz = n[k * 3 + 2];
          const lam = Math.max(0, nx * L[0] + ny * L[1] + nz * L[2]);
          const spec = 0.4 * Math.pow(Math.max(0, nz * 0.9 + nx * L[0] * 0.3 - ny * 0.2), 30);
          const fres = Math.pow(1 - nz, 3);
          let b = (0.08 + 0.55 * lam + spec + 1.3 * fres) * scan * fade;
          b *= flicker;
          b += extra * fade;
          if (mic > 0) b += 0.35 * mic * fade * gauss(Math.abs(y) - ripple, 0.03);
          b *= this.bright;
          const x = (i * P - this.cx) / unit;
          const lips = 0.5 * speech * gauss(x, 0.05) * gauss(y - 0.262, 0.012);
          d[o] = clamp(color[0] * b + rim[0] * b * fres + 255 * lips, 0, 255);
          d[o + 1] = clamp(color[1] * b + rim[1] * b * fres + 220 * lips, 0, 255);
          d[o + 2] = clamp(color[2] * b + rim[2] * b * fres + 255 * lips, 0, 255);
          d[o + 3] = clamp(255 * Math.min(1, b * 1.2), 0, 255);
        }
      }
      this.layerCtx.putImageData(this.image, 0, 0);

      const grad = ctx.createRadialGradient(this.cx, cy, 0, this.cx, cy, Math.max(w, h) * 0.8);
      grad.addColorStop(0, "rgb(10,22,48)");
      grad.addColorStop(1, "rgb(2,5,12)");
      ctx.globalCompositeOperation = "source-over";
      ctx.fillStyle = grad;
      ctx.fillRect(0, 0, w, h);
      ctx.save();
      ctx.globalCompositeOperation = "lighter";
      // Now and then the projection jumps sideways for a frame.
      const jitter = motion && Math.sin(t * 37) > 0.97 ? 3 : 0;
      ctx.imageSmoothingEnabled = true;
      ctx.drawImage(this.layer, jitter, 0, gw * P, gh * P);
      ctx.filter = "blur(8px)";
      ctx.globalAlpha = 0.7;
      ctx.drawImage(this.layer, 0, 0, gw * P, gh * P);
      ctx.filter = "blur(24px)";
      ctx.globalAlpha = 0.45;
      ctx.drawImage(this.layer, 0, 0, gw * P, gh * P);
      ctx.restore();
    }
  }

  window.ArvexFaces = Object.assign(window.ArvexFaces || {}, { hologram: HologramFace });
})();
