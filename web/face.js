/* ARVEX holographic face: the "humanoid view".
 *
 * Drawn to match the reference frame Dilshan shared, measured against it: a
 * glowing neon outline of a head and shoulders with small ears and no drawn
 * eyes or mouth, filled with thin contour lines like a topographic map. An
 * orange core glows low in the face, gold lightning runs down the neck in a V
 * to a sparkling node on the chest, a plume of particles rises from the crown,
 * thin rings sit behind the head, and bright blue mountains with gold
 * lightning rise on both sides at shoulder height.
 *
 * Everything is 2D canvas with additive blending, in "head units": 1 unit is
 * the height of the head, and (0, 0) is the middle of the head.
 *
 * Split by feature (#1715): the tokens, shapes and drawing live in the web/face-*.js parts, which the
 * pages load just before this file, in the order web/index.html lists them.
 */
(function () {
  "use strict";

  const F = window.ArvexContour;  // web/face-tokens.js and the other parts
  const { TOKENS, TV_STATES, clamp, lerp, rgb, rand, QUALITY, paceStep, EASED, SCENE_DPR, SCENE_INTRO_FPS,
    SCENE_IDLE_FPS, buildOutline, buildFaceLines, buildBodyLines, buildLandscape, THEMED, THEME_SLOTS, THEME_BASE,
    BLUE, GOLD } = F;

  class Face {
    /** `scene: true` draws only the landscape and rings, for the side screens; `startAt` (epoch ms) holds the intro. */
    constructor(canvas, options = {}) {
      this.canvas = canvas;
      this.scene = !!options.scene;
      this.noBloom = this.scene;  // the side screens never need the bloom
      this.startAt = options.startAt || 0;
      this.ctx = canvas.getContext("2d");
      // The particles go to the graphics chip in one draw call when it can (web/particles-gl.js).
      const noGpu = options.noGpu || /[?&]gpu=0(&|$)/.test(location.search);  // ?gpu=0 compares with the 2D drawing
      this.points = window.ArvexPoints && !noGpu ? window.ArvexPoints.create() : null;
      this.quality = 0;  // 0 is full quality; see QUALITY
      this.reducedMotion = window.matchMedia && window.matchMedia("(prefers-reduced-motion: reduce)").matches;
      const small = Math.min(window.innerWidth, window.innerHeight) < 600;
      this.outline = buildOutline();
      this.faceLines = buildFaceLines();
      this.bodyLines = buildBodyLines();
      // Each neck and chest line with its side: the rows once, the fountain and arches on both sides.
      const { rows, fountain, arches } = this.bodyLines;
      this.bodyStrokes = rows.map((pts) => [pts, 1]).concat(fountain.concat(arches).flatMap((pts) => [[pts, 1], [pts, -1]]));
      this.land = buildLandscape(Math.round(TOKENS.landscape.points * (small || this.scene ? 0.6 : 1)));
      this.spray = Array.from({ length: Math.round(TOKENS.spray * (small ? 0.6 : 1)) }, () => this.newSpark(true));
      this.swirl = Array.from({ length: small ? 260 : 420 }, (_, k) => ({ k, delay: rand(), side: rand() < 0.5 ? -1 : 1, s: rand(), r: rand() }));
      this.veins = [];
      this.veinTimer = 0;
      this.trail = null;      // the window trail being played, and the one it replaced, still fading (#1213)
      this.oldTrail = null;
      this.glow = null;       // reduced motion: {x, y, age}
      this.rawDt = 0;
      this.trailAdd = (x, y, size, color, alpha) => {  // into the WebGL batch, or straight onto the 2D canvas
        if (this.pts) { this.pts.add(x, y, size, color, alpha); return; }
        this.ctx.globalAlpha = alpha;
        this.ctx.fillStyle = rgb([color[0] * 255, color[1] * 255, color[2] * 255], 1);
        this.ctx.fillRect(x - size / 2, y - size / 2, size, size);
      };
      this.state = "idle";
      this.layout = "desk";
      this.theme = window.ArvexPalette.create(THEMED, THEME_BASE, THEME_SLOTS);  // today's look until setPalette (#1239)
      const s0 = TOKENS.states.idle;
      this.v = Object.assign({}, s0, { color: s0.color.slice() });
      this.intro = this.reducedMotion ? 1 : 0;
      this.micLevel = 0;
      this.speechLevel = 0;
      this.smoothMic = 0;
      this.smoothSpeech = 0;
      this.time = 0;
      this.dt = 0;
      // Running phases moved by the eased speeds: the face lines' waves, the chest lines' dashes, the rings' dashes.
      this.flowPhase = 0;
      this.dashPhase = 0;
      this.spinPhase = 0;
      this.ripples = [];
      this.nextIdleRipple = 1.5;
      this.lastPeak = 0;
      this.prevLevel = 0;
      this.last = performance.now();
      this.resize();
      this.onResize = () => this.resize();
      window.addEventListener("resize", this.onResize);
      this.tick = (t) => this.frame(t);  // one callback for every frame, not a new one each time
      requestAnimationFrame(this.tick);
    }

    setConfirming(on) { this.confirming = !!on; }
    setState(state) { if (TOKENS.states[state]) this.state = state; }
    setLayout(layout) { this.layout = layout === "tv" ? "tv" : "desk"; }
    setMicLevel(level) { this.micLevel = clamp(level, 0, 1); }
    setSpeechLevel(level) { this.speechLevel = clamp(level, 0, 1); }
    /** A theme's palette, or null for today's look (#1239). It eases in like a state change. */
    setPalette(p, instant) { this.theme.set(p, instant || this.reducedMotion); this.landscapeGl(); }
    /** The WebGL mountains take the landscape colours as 0-1 copies: follow a theme's change. */
    landscapeGl() {
      for (let c = 0; c < 3; c++) { BLUE[c] = TOKENS.landscape.blue[c] / 255; GOLD[c] = TOKENS.landscape.gold[c] / 255; }
    }
    /** Play the swirl-in again; `fromSand` starts it where the sand from the other screens ends. */
    replayIntro(fromSand = false) {
      this.emitter = fromSand ? TOKENS.sandEmitter : TOKENS.emitter;
      if (!this.reducedMotion) this.intro = 0;
    }

    resize() {
      // Side-screen scenes draw at a lower resolution: they are background on big screens, and the
      // GPU (often a laptop's built-in one) has to keep the face smooth.
      const dpr = this.scene ? SCENE_DPR : Math.min(window.devicePixelRatio || 1, 2) * QUALITY[this.quality].scale;
      this.dpr = dpr;
      this.w = this.canvas.clientWidth;
      this.h = this.canvas.clientHeight;
      this.canvas.width = Math.round(this.w * dpr);
      this.canvas.height = Math.round(this.h * dpr);
      this.ctx.setTransform(dpr, 0, 0, dpr, 0, 0);
      // Head size: fit the shoulders on narrow (portrait) screens too.
      this.unit = Math.min(this.h * TOKENS.headSize, this.w * 0.5);
      this.cx = this.w / 2;
      // On tall (portrait) screens, sit the figure low enough that the chest reaches the bottom edge.
      this.cy = Math.max(this.h * TOKENS.centerY, this.h - 1.45 * this.unit);
      if (this.scene) this.cy = this.h * 0.42;  // no figure: the mountains sit a little below the middle
      this.ctx.fillStyle = rgb(TOKENS.background, 1);
      this.ctx.fillRect(0, 0, this.w, this.h);
    }

    // Head units to screen pixels.
    X(x) { return this.cx + x * this.unit; }
    Y(y) { return this.cy + y * this.unit; }

    ease(dt) {
      const target = (this.layout === "tv" ? TV_STATES : TOKENS.states)[this.state];
      const k = 1 - Math.exp(-TOKENS.transition * dt);
      const v = this.v;
      if (this.theme.step(k)) this.landscapeGl();
      for (const key of EASED) v[key] = lerp(v[key], target[key], k);
      const tint = this.confirming ? TOKENS.confirm : null;
      for (let c = 0; c < 3; c++) v.color[c] = lerp(v.color[c], tint ? lerp(target.color[c], tint.color[c], tint.mix) : target.color[c], k);
      this.smoothMic = lerp(this.smoothMic, this.state === "listening" ? this.micLevel : 0, 1 - Math.exp(-12 * dt));
      this.smoothSpeech = lerp(this.smoothSpeech, this.state === "speaking" ? this.speechLevel : 0, 1 - Math.exp(-18 * dt));
    }

    /** Stop drawing, so another face design can take over the page. */
    destroy() {
      this.stopped = true;
      window.removeEventListener("resize", this.onResize);
    }

    frame(now) {
      if (this.stopped) return;
      if (this.paused) {  // hidden while the sand comes in: draw nothing, so the sand gets the graphics chip
        this.last = now;
        this.paceFrom = 0;
        requestAnimationFrame(this.tick);
        return;
      }
      // Side-screen scenes run at about 30 fps while the landscape gathers, then idle at a few frames a
      // second, so they leave the GPU to the face.
      const sceneFps = this.intro < 1 ? SCENE_INTRO_FPS : SCENE_IDLE_FPS;
      if (this.scene && now - this.last < 1000 / sceneFps) { requestAnimationFrame(this.tick); return; }
      const dt = Math.min(0.05, (now - this.last) / 1000);
      if (!this.scene) this.pace(now, now - this.last);
      this.last = now;
      const motion = this.reducedMotion ? 0.35 : 1;
      this.time += dt * motion;
      this.dt = dt * motion;
      this.rawDt = dt;
      if (Date.now() >= this.startAt) this.intro = Math.min(1, this.intro + dt / TOKENS.intro);
      this.ease(dt);
      // Always ask for the next frame, so one bad frame can't blank the face for good.
      requestAnimationFrame(this.tick);
      this.update();
      // A hidden or minimised window can have a 0×0 canvas, which canvas drawing calls reject.
      if (this.canvas.width && this.canvas.height) this.draw();
    }
  }

  // The parts' methods, copied as they are: not enumerable, like methods written in the class above.
  for (const part of F.parts) {
    for (const name of Object.getOwnPropertyNames(part.prototype)) {
      if (name !== "constructor") Object.defineProperty(Face.prototype, name, Object.getOwnPropertyDescriptor(part.prototype, name));
    }
  }

  window.ArvexFace = Face;
  window.ArvexFaceTokens = TOKENS;
  window.ArvexFacePace = { paceStep, QUALITY };  // for tests
  // Face designs register here; web/app.js picks one (see ARVEX_FACE).
  window.ArvexFaces = Object.assign(window.ArvexFaces || {}, { contour: Face });
})();
