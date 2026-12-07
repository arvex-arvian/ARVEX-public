/* The window trail (#1213): when ARVEX moves a window to another screen, a short stream of particles flies
   across the face from the edge that points at the old screen to the edge that points at the new one.
   `plan` is the direction maths (plain functions, so a test can run them in node); `Trail` plays one trail and
   draws it through an `add(x, y, size, color, alpha)` callback, the same call the face's other particles use.
   It never touches the face state. All look numbers come from `TOKENS.trail` in web/face-tokens.js. */
(function () {
  "use strict";

  const clamp = (x, a, b) => Math.min(b, Math.max(a, x));
  const smooth = (x) => { const k = clamp(x, 0, 1); return k * k * (3 - 2 * k); };
  const ease = (x) => (x < 0.5 ? 2 * x * x : 1 - Math.pow(-2 * x + 2, 2) / 2);

  const centre = (r) => ({ x: r.x + r.width / 2, y: r.y + r.height / 2 });
  const inside = (r, p) => p.x >= r.x && p.x < r.x + r.width && p.y >= r.y && p.y < r.y + r.height;
  const valid = (r) => !!r && [r.x, r.y, r.width, r.height].every(Number.isFinite) && r.width > 0 && r.height > 0;

  /** The point where a ray from the middle of a w×h canvas, heading (dx, dy), leaves a box `inset` in from the edges. */
  function edgePoint(dx, dy, w, h, inset) {
    const hx = (w / 2) * (1 - 2 * inset), hy = (h / 2) * (1 - 2 * inset);
    const k = Math.min(dx ? hx / Math.abs(dx) : Infinity, dy ? hy / Math.abs(dy) : Infinity);
    return { x: w / 2 + dx * k, y: h / 2 + dy * k };
  }

  /**
   * Where the trail runs, in canvas pixels, or null if the message is unusable.
   * `msg` is {old, new} screen rectangles (physical pixels, virtual desktop); `facePoint` is the middle of the
   * face's own window in the same space (or null if unknown); `core` is the face's core in canvas pixels.
   * Start: the canvas edge toward the old screen, seen from the face's screen (the core if the face is on that
   * screen). End: the same for the new screen. If the face's screen is unknown, the trail runs the way the
   * window moved, through the middle.
   */
  function plan(msg, facePoint, w, h, core, tokens) {
    if (!msg || !valid(msg.old) || !valid(msg.new) || !(w > 0) || !(h > 0)) return null;
    const oldC = centre(msg.old), newC = centre(msg.new);
    const onOld = !!facePoint && inside(msg.old, facePoint), onNew = !!facePoint && inside(msg.new, facePoint);
    const ends = (to, here) => {
      if (here) return { ...core, core: true };
      const from = facePoint || null;
      let dx, dy;
      if (from) { dx = to.x - from.x; dy = to.y - from.y; }
      else { dx = to === oldC ? oldC.x - newC.x : newC.x - oldC.x; dy = to === oldC ? oldC.y - newC.y : newC.y - oldC.y; }
      if (Math.hypot(dx, dy) < 1) return { ...core, core: true };
      return { ...edgePoint(dx, dy, w, h, tokens.inset), core: false };
    };
    const start = ends(oldC, onOld), end = ends(newC, onNew);
    const mx = (start.x + end.x) / 2, my = (start.y + end.y) / 2;
    const vx = end.x - start.x, vy = end.y - start.y;
    const len = Math.hypot(vx, vy);
    // The throw arc bows toward the top of the screen; a (nearly) vertical path bows to the right.
    let nx = vy / (len || 1), ny = -vx / (len || 1);
    if (Math.abs(ny) < 0.5) { nx = 1; ny = 0; } else if (ny > 0) { nx = -nx; ny = -ny; }
    return {
      start, end, len,
      ctrl: { x: mx + nx * tokens.arc * len, y: my + ny * tokens.arc * len },
      dir: len ? { x: vx / len, y: vy / len } : { x: 1, y: 0 },
      side: { x: -(vy / (len || 1)), y: vx / (len || 1) },
    };
  }

  function bezier(p, e, out) {
    const a = (1 - e) * (1 - e), b = 2 * (1 - e) * e, c = e * e;
    out.x = a * p.start.x + b * p.ctrl.x + c * p.end.x;
    out.y = a * p.start.y + b * p.ctrl.y + c * p.end.y;
  }

  const GHOST_STEP = 0.045;  // how far behind (in path fraction) each ghost dot trails

  class Trail {
    /** `plan` from plan(); `count` particles; `rand` gives 0..1. Everything the frames need is made here, once. */
    constructor(tokens, planned, count, rand) {
      this.t = tokens;
      this.plan = planned;
      this.age = 0;
      this.count = count;
      this.delay = new Float32Array(count);
      this.offset = new Float32Array(count);
      this.size = new Float32Array(count);
      this.drift = new Float32Array(count);
      for (let i = 0; i < count; i++) {
        this.delay[i] = rand() * tokens.stagger;
        this.offset[i] = (rand() * 2 - 1) * tokens.spread;
        this.size[i] = 1.6 + rand();
        this.drift[i] = 0.4 + rand();
      }
      this.life = tokens.duration - tokens.stagger;  // one particle's own time, from fade-in to gone
      this.fadedFor = -1;  // >= 0 once a newer trail replaced this one: seconds since then
      this.tmp = { x: 0, y: 0 };
    }

    /** A newer trail starts: this one fades out over `replaceFade` seconds. */
    replace() { if (this.fadedFor < 0) this.fadedFor = 0; }

    step(dt) {
      this.age += dt;
      if (this.fadedFor >= 0) this.fadedFor += dt;
    }

    get done() {
      return this.age >= this.t.duration || (this.fadedFor >= 0 && this.fadedFor >= this.t.replaceFade);
    }

    /** Add this frame's points (3 per particle: head and ghosts). `unitPx` is one head unit in CSS pixels. */
    draw(add, dpr, unitPx, scale, head, ghost) {
      const t = this.t, p = this.plan, o = this.tmp;
      const gate = this.fadedFor >= 0 ? 1 - this.fadedFor / t.replaceFade : 1;
      if (gate <= 0) return;
      const inEnd = t.fadeIn / this.life, outStart = 1 - t.fadeOut / this.life;
      const travel = outStart - inEnd;
      for (let i = 0; i < this.count; i++) {
        const u = (this.age - this.delay[i]) / this.life;
        if (u <= 0 || u >= 1) continue;
        const e = ease(clamp((u - inEnd) / travel, 0, 1));
        const scatter = u > outStart ? (u - outStart) / (1 - outStart) : 0;
        const alpha = t.alpha * gate * (u < inEnd ? smooth(u / inEnd) : 1) * (1 - smooth(scatter));
        const sz = this.size[i] * scale * dpr;
        const side = this.offset[i] * unitPx * (1 + scatter * 2);
        const push = scatter * this.drift[i] * 0.08 * unitPx;
        for (let g = 0; g <= t.ghosts; g++) {
          bezier(p, clamp(e - g * GHOST_STEP, 0, 1), o);
          const x = (o.x + p.side.x * side + p.dir.x * push) * dpr, y = (o.y + p.side.y * side + p.dir.y * push) * dpr;
          add(x, y, sz * (g ? 0.8 : 1), g ? ghost : head, alpha * (g ? 0.5 / g : 1));
        }
      }
    }
  }

  /** 0..1..0 envelope of the reduced-motion glow (smoothstep up to the middle, and back). */
  function calmLevel(age, duration) {
    const u = clamp(age / duration, 0, 1);
    return smooth(u < 0.5 ? u * 2 : (1 - u) * 2);
  }

  const api = { plan, edgePoint, Trail, calmLevel, centre, inside, valid };
  if (typeof window !== "undefined") window.ArvexTrail = api;
  if (typeof module !== "undefined" && module.exports) module.exports = api;  // node, for the tests
})();
