/* ARVEX face design "jarvis": a stylised HUD head. A low-poly triangle mesh
 * with flat shading turns slowly inside spinning rings; the eyes are glowing
 * slits that blink, the mouth draws ARVEX's voice as a wave, and a ring of
 * ticks around the head moves with the voice. Needs web/head.js.
 */
(function () {
  "use strict";

  const H = window.ArvexHead;
  const { clamp, smooth, lerp } = H;

  const TOKENS = {
    headSize: 0.52,     // head height as a fraction of the screen height
    centerY: 0.4,       // middle of the head, as a fraction of the screen height
    rows: 30,           // mesh rows, crown to chin
    cols: 22,           // mesh columns, ear to ear
    light: [-0.4, -0.5, 0.77],
    turn: 0.25,         // how far the head turns, in radians
    blinkEvery: 5,      // seconds between blinks
    eye: [170, 240, 255],
    eyeThinking: [255, 200, 110],
    transition: 7,      // how fast colours ease between states (per second)
    intro: 1.5,         // seconds for the mesh to draw itself on load
    shades: 6,          // brightness levels for the flat-shaded triangles
  };

  /** The mesh: rows of points from crown to chin, each row spread across the head's width. */
  function buildMesh() {
    let seed = 3;
    const rand = () => { seed = (seed * 1664525 + 1013904223) >>> 0; return seed / 4294967296; };
    const grid = [];
    for (let r = 0; r <= TOKENS.rows; r++) {
      const y = -0.517 + (0.995 * r) / TOKENS.rows, w = H.headHalf(y), row = [];
      for (let c = 0; c <= TOKENS.cols; c++) {
        const u = -1 + (2 * c) / TOKENS.cols;
        const edge = c === 0 || c === TOKENS.cols || r === 0 || r === TOKENS.rows;
        // A little jitter inside, so it reads as a scan rather than a grid.
        row.push([u * w * 0.995 + (edge ? 0 : (rand() - 0.5) * 0.012), y + (edge ? 0 : (rand() - 0.5) * 0.01)]);
      }
      grid.push(row);
    }
    return grid;
  }

  class JarvisFace {
    constructor(canvas) {
      this.canvas = canvas;
      this.ctx = canvas.getContext("2d");
      this.reducedMotion = window.matchMedia && window.matchMedia("(prefers-reduced-motion: reduce)").matches;
      this.mesh = buildMesh();
      this.state = "idle";
      // Today's look until setPalette (#1239). Thinking's eyes stay warm in every theme, like its outline.
      this.theme = H.themed({ eye: [TOKENS.eye, "glow"], eyeThinking: [TOKENS.eyeThinking, "think"] });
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
      const dpr = Math.min(window.devicePixelRatio || 1, 2);
      this.w = Math.max(1, this.canvas.clientWidth);
      this.h = Math.max(1, this.canvas.clientHeight);
      this.canvas.width = Math.round(this.w * dpr);
      this.canvas.height = Math.round(this.h * dpr);
      this.ctx.setTransform(dpr, 0, 0, dpr, 0, 0);
      this.unit = Math.min(this.h * TOKENS.headSize, this.w * 0.45);
      this.cx = this.w / 2;
      this.cy = this.h * TOKENS.centerY;
      this.bg = this.ctx.createRadialGradient(this.cx, this.cy, 0, this.cx, this.cy, Math.max(this.w, this.h) * 0.8);
      this.bg.addColorStop(0, "rgb(10,22,48)");
      this.bg.addColorStop(1, "rgb(2,5,12)");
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
      const { ctx, w, h, unit, cx, cy } = this;
      const t = this.time, motion = this.reducedMotion ? 0 : 1;
      const speech = this.smoothSpeech, mic = this.smoothMic, bright = this.bright;
      const col = this.color.map((v) => v | 0).join(",");
      const L = TOKENS.light;
      const yaw = motion * TOKENS.turn * Math.sin(t * 0.3), cs = Math.cos(yaw), sn = Math.sin(yaw);
      const mouth = speech * 0.6;

      ctx.globalCompositeOperation = "source-over";
      ctx.fillStyle = this.bg;
      ctx.fillRect(0, 0, w, h);
      ctx.globalCompositeOperation = "lighter";

      // The mesh draws itself from the crown down on load.
      const rowsShown = Math.ceil(TOKENS.rows * smooth(0, 1, this.intro));
      const P = this.mesh.map((row) => row.map(([x, y]) => {
        const z = Math.max(0, H.headDepth(x, y, mouth));
        return [cx + (x * cs + z * sn) * unit, cy + y * unit, x, y, z];
      }));
      // Triangles are grouped into a few brightness levels, so each level is one fill.
      const levels = TOKENS.shades, fills = Array.from({ length: levels }, () => new Path2D()), edges = new Path2D();
      for (let r = 0; r < rowsShown; r++) {
        for (let c = 0; c < TOKENS.cols; c++) {
          const a = P[r][c], b = P[r][c + 1], cc = P[r + 1][c], dd = P[r + 1][c + 1];
          const tris = (r + c) % 2 ? [[a, b, dd], [a, dd, cc]] : [[a, b, cc], [b, dd, cc]];
          for (const [p, q, s] of tris) {
            // Flat shading from the triangle's own normal.
            const ux = q[2] - p[2], uy = q[3] - p[3], uz = q[4] - p[4];
            const vx = s[2] - p[2], vy = s[3] - p[3], vz = s[4] - p[4];
            let nx = uy * vz - uz * vy, ny = uz * vx - ux * vz, nz = ux * vy - uy * vx;
            let l = Math.hypot(nx, ny, nz) || 1;
            if (nz < 0) l *= -1;
            nx /= l; ny /= l; nz /= l;
            const lam = Math.max(0, (nx * cs + nz * sn) * L[0] + ny * L[1] + (-nx * sn + nz * cs) * L[2]);
            for (const path of [fills[Math.min(levels - 1, (lam * levels) | 0)], edges]) {
              path.moveTo(p[0], p[1]); path.lineTo(q[0], q[1]); path.lineTo(s[0], s[1]); path.closePath();
            }
          }
        }
      }
      fills.forEach((path, i) => {
        ctx.fillStyle = `rgba(${col},${(0.04 + 0.28 * (i + 0.5) / levels) * bright})`;
        ctx.fill(path);
      });
      ctx.lineJoin = "round";
      ctx.lineWidth = 0.8;
      ctx.strokeStyle = `rgba(${col},${0.5 * bright})`;
      ctx.stroke(edges);
      ctx.fillStyle = `rgba(200,240,255,${0.8 * bright})`;
      ctx.beginPath();
      for (let r = 0; r <= rowsShown; r++) for (const p of P[r]) ctx.rect(p[0] - 1, p[1] - 1, 2, 2);
      ctx.fill();

      if (this.intro > 0.8) this.drawFeatures(cs, sn, speech, t, motion);
      this.drawRings(col, t, motion, this.state === "speaking" ? speech : this.state === "listening" ? mic : 0.15);
      this.drawShoulders(col, cs);
      ctx.globalCompositeOperation = "source-over";
    }
  }
  Object.assign(JarvisFace.prototype, window.ArvexJarvisDraw(TOKENS));  // web/face-jarvis-draw.js

  window.ArvexFaces = Object.assign(window.ArvexFaces || {}, { jarvis: JarvisFace });
})();
