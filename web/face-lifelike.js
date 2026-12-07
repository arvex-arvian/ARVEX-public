/* ARVEX face design "lifelike": a realistic head and shoulders made of glowing
 * particles. The head is lit from the upper left with a rim light, the eyes
 * have glowing irises and blink, the lips open with ARVEX's voice, and the
 * head turns slowly. Thinking sends a warm band down the face; listening sends
 * ripples out with the mic level. Needs web/head.js.
 */
(function () {
  "use strict";

  const H = window.ArvexHead;
  const { clamp, lerp } = H;

  const TOKENS = {
    background: [6, 13, 30],
    headSize: 0.52,      // head height as a fraction of the screen height
    centerY: 0.4,        // middle of the head, as a fraction of the screen height
    spacing: 0.0052,     // distance between particles, in head units
    light: [-0.45, -0.5, 0.74],
    turn: 0.2,           // how far the head turns, in radians
    blinkEvery: 4.7,     // seconds between blinks
    iris: [150, 230, 255],
    transition: 7,       // how fast colours ease between states (per second)
    intro: 2.2,          // seconds for the particles to gather on load
    mouths: [0, 0.5, 1], // mouth openings with precomputed shapes
  };

  /** Particles on the surface of the bust, with their depth and normal for each mouth opening. */
  function buildSurface() {
    let seed = 7;
    const rand = () => { seed = (seed * 1664525 + 1013904223) >>> 0; return seed / 4294967296; };
    const s = TOKENS.spacing, xs = [], ys = [], rs = [], head = [];
    for (let y = -0.52; y < 1.3; y += s) {
      for (let x = -0.85; x < 0.85; x += s) {
        const px = x + (rand() - 0.5) * s, py = y + (rand() - 0.5) * s;
        if (H.depth(px, py, 0) < 0) continue;
        xs.push(px); ys.push(py); rs.push(rand()); head.push(H.headDepth(px, py, 0) >= 0 ? 1 : 0);
      }
    }
    const n = xs.length;
    const shapes = TOKENS.mouths.map((m) => {
      const z = new Float32Array(n), nx = new Float32Array(n), ny = new Float32Array(n), nz = new Float32Array(n);
      for (let i = 0; i < n; i++) {
        z[i] = Math.max(0, H.depth(xs[i], ys[i], m));
        [nx[i], ny[i], nz[i]] = H.normal(xs[i], ys[i], m);
      }
      return { z, nx, ny, nz };
    });
    return { n, x: Float32Array.from(xs), y: Float32Array.from(ys), r: Float32Array.from(rs), head: Uint8Array.from(head), shapes };
  }

  let surface = null;  // built once, shared if the design is shown again

  class LifelikeFace {
    constructor(canvas) {
      this.canvas = canvas;
      this.ctx = canvas.getContext("2d");
      this.reducedMotion = window.matchMedia && window.matchMedia("(prefers-reduced-motion: reduce)").matches;
      surface = surface || buildSurface();
      this.glow = document.createElement("canvas");
      this.state = "idle";
      this.theme = H.themed({ iris: [TOKENS.iris, "glow"], background: [TOKENS.background, "background"] });  // #1239
      this.color = H.STATES.idle.color.slice();
      this.bright = H.STATES.idle.bright;
      this.micLevel = this.speechLevel = this.smoothMic = this.smoothSpeech = 0;
      this.time = 0;
      this.intro = this.reducedMotion ? 1 : 0;
      this.last = performance.now();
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
    destroy() { this.stopped = true; window.removeEventListener("resize", this.onResize); }

    resize() {
      // One canvas pixel per CSS pixel: the particles are drawn pixel by pixel, so a
      // 2x screen would cost four times as much for little gain.
      // At least 1 pixel: a minimised window has no size, and a 0-size image throws.
      this.w = Math.max(1, this.canvas.clientWidth);
      this.h = Math.max(1, this.canvas.clientHeight);
      this.canvas.width = this.w;
      this.canvas.height = this.h;
      this.ctx.setTransform(1, 0, 0, 1, 0, 0);
      this.unit = Math.min(this.h * TOKENS.headSize, this.w * 0.55);
      this.cx = this.w / 2;
      this.cy = this.h * TOKENS.centerY;
      this.image = this.ctx.createImageData(this.w, this.h);
      this.glow.width = Math.ceil(this.w / 4);
      this.glow.height = Math.ceil(this.h / 4);
      this.layer = document.createElement("canvas");
      this.layer.width = this.w;
      this.layer.height = this.h;
      this.layerCtx = this.layer.getContext("2d");
      this.glowCtx = this.glow.getContext("2d");
      this.paintBackground();
      // A new size may be faster or slower: start again with every particle.
      this.stride = 1;
      this.slow = this.fast = 0;
    }

    /** The background gradient, made again only when the size or the theme's background colour changes. */
    paintBackground() {
      const bg = this.theme.live.background;
      this.bgShown = bg.slice();
      this.background = this.ctx.createRadialGradient(this.cx, this.cy, 0, this.cx, this.cy, Math.max(this.w, this.h) * 0.8);
      this.background.addColorStop(0, `rgb(${(bg[0] | 0) + 4},${(bg[1] | 0) + 9},${(bg[2] | 0) + 18})`);
      this.background.addColorStop(1, "rgb(2,5,12)");
    }

    frame(now) {
      if (this.stopped) return;
      const dt = Math.min(0.05, (now - this.last) / 1000);
      this.last = now;
      this.time += dt;
      // If frames stay slow (under about 40 fps for 3 seconds), draw fewer particles: every
      // 2nd, then every 3rd. After 10 seconds of smooth frames, step back up one level.
      if (!document.hidden) {
        this.slow = dt > 0.025 ? this.slow + dt : 0;
        this.fast = dt < 0.02 ? this.fast + dt : 0;
      }
      if (this.slow > 3 && this.stride < 3) { this.stride++; this.slow = 0; }
      if (this.fast > 10 && this.stride > 1) { this.stride--; this.fast = 0; }
      this.intro = Math.min(1, this.intro + dt / TOKENS.intro);
      const k = 1 - Math.exp(-TOKENS.transition * dt);
      const target = H.STATES[this.state];
      const tint = this.confirming ? H.CONFIRM_TINT : null;
      this.theme.step(k);
      const goal = this.theme.live[this.state], bg = this.theme.live.background, was = this.bgShown;
      if (bg[0] !== was[0] || bg[1] !== was[1] || bg[2] !== was[2]) this.paintBackground();  // only mid-theme-change
      for (let i = 0; i < 3; i++) this.color[i] = lerp(this.color[i], tint ? lerp(goal[i], tint.color[i], tint.mix) : goal[i], k);
      this.bright = lerp(this.bright, target.bright, k);
      this.smoothMic = lerp(this.smoothMic, this.state === "listening" ? this.micLevel : 0, 1 - Math.exp(-18 * dt));
      this.smoothSpeech = lerp(this.smoothSpeech, this.state === "speaking" ? this.speechLevel : 0, 1 - Math.exp(-18 * dt));
      this.draw();
      requestAnimationFrame((t) => this.frame(t));
    }
  }
  Object.assign(LifelikeFace.prototype, window.ArvexLifelikeDraw(TOKENS, () => surface));  // web/face-lifelike-draw.js

  window.ArvexFaces = Object.assign(window.ArvexFaces || {}, { lifelike: LifelikeFace });
})();
