/* The contour face's moving parts: sparks, ripples and the neck lightning (moved out of face.js, #1715). */
(function () {
  "use strict";

  const F = window.ArvexContour;
  const { TOKENS, lerp, rand, HEAD_TOP, NODE_Y, headHalf, bodyHalf } = F;

  class FaceMotion {
    /** A spark starting out, written into `s` when given: the frame loop reuses its sparks instead of making new ones. */
    newSpark(scatter, s = { x: 0, y: 0, vx: 0, vy: 0, life: 0, age: 0, size: 0 }) {
      const r = rand();
      const side = rand() < 0.5 ? -1 : 1;
      if (r < 0.55) {
        // The plume: rises from the crown straight up to the top of the screen.
        const x = (rand() - 0.5) * 0.5 * Math.pow(rand(), 0.7);
        s.x = x; s.y = HEAD_TOP + 0.02 + x * x * 2;
        s.vx = x * 0.35 + (rand() - 0.5) * 0.05; s.vy = -0.12 - Math.pow(rand(), 1.5) * 0.45;
        s.life = 1.4 + rand() * 2.6;
      } else if (r < 0.9) {
        // Shedding off the sides of the head, drifting out and up like an aura.
        const y = lerp(-0.45, 0.4, rand());
        s.x = side * headHalf(y); s.y = y;
        s.vx = side * (0.02 + rand() * 0.09); s.vy = -0.04 - rand() * 0.1; s.life = 0.8 + rand() * 2.2;
      } else {
        // Lifting off the shoulders.
        const y = lerp(0.62, 1.05, rand());
        s.x = side * bodyHalf(y); s.y = y;
        s.vx = side * (0.01 + rand() * 0.06); s.vy = -0.04 - rand() * 0.08; s.life = 0.8 + rand() * 1.8;
      }
      s.age = scatter ? rand() * s.life : 0;
      s.size = 0.6 + rand() * 1.5;
      return s;
    }

    /** Move the sparks, re-strike the veins and send ripples. */
    update() {
      const { dt, v } = this;
      const t = this.time;
      for (let i = 0; i < this.spray.length; i++) {
        const s = this.spray[i];
        s.age += dt;
        s.x += s.vx * dt * (0.6 + v.flow * 0.4);
        s.y += s.vy * dt * (0.6 + v.flow * 0.4);
        if (s.age > s.life) this.newSpark(false, s);
      }
      this.flowPhase += dt * (0.8 + v.flow * 2);
      this.dashPhase += dt * (0.5 + v.flow);
      this.spinPhase += dt * v.spin;
      this.veinTimer -= dt;
      if (this.veinTimer <= 0 || !this.veins.length) {
        this.veins = this.strikeVeins();
        this.veinTimer = this.reducedMotion ? 1.5 : 0.09 + rand() * 0.12;
      }
      // Ripples: now and then at rest, and on voice peaks while listening or speaking.
      const R = TOKENS.ripples;
      const spawn = (strength) => {
        if (this.ripples.length >= R.max) this.ripples.shift();
        this.ripples.push({ born: t, strength });
        this.lastPeak = t;
      };
      if (this.intro >= 1) {
        if (this.state === "idle" && t > this.nextIdleRipple && !this.reducedMotion) {
          spawn(0.6);
          this.nextIdleRipple = t + R.idleEvery;
        }
        const level = this.state === "listening" ? this.smoothMic : this.smoothSpeech;
        if (level > R.peak && this.prevLevel <= R.peak && t - this.lastPeak > R.gap) spawn(0.5 + level * 0.5);
        this.prevLevel = level;
        if (this.state !== "idle") this.nextIdleRipple = Math.max(this.nextIdleRipple, t + 1.5);
      }
      while (this.ripples.length && t - this.ripples[0].born > R.life) this.ripples.shift();
    }

    /** Gold lightning down the neck: two bolts on each side run down and in, making a V that joins into one stem above the chest node. */
    strikeVeins() {
      const veins = [];
      const joinY = 0.98;
      for (const side of [-1, 1]) {
        for (const x0 of [0.135, 0.075]) {
          const y0 = 0.63 + rand() * 0.04;
          const pts = [];
          const steps = 7;
          let kink = rand() < 0.5 ? -1 : 1;
          for (let k = 0; k <= steps; k++) {
            const f = k / steps;
            const y = lerp(y0, joinY, f) + (k && k < steps ? (rand() - 0.5) * 0.03 : 0);
            // A clean V with a few lightning kinks that alternate side to side.
            const x = lerp(x0, 0.018, Math.pow(f, 1.3)) + kink * (0.008 + rand() * 0.02) * (1 - f * 0.5);
            kink = -kink;
            pts.push([side * x, y]);
          }
          veins.push(pts);
          if (rand() < 0.7) {
            const from = pts[2 + Math.floor(rand() * 5)];
            veins.push([from, [from[0] + side * (0.025 + rand() * 0.02), from[1] + 0.035], [from[0] + side * (0.035 + rand() * 0.03), from[1] + 0.075]]);
          }
        }
      }
      // The stem down to the node.
      const stem = [[0, joinY - 0.02]];
      for (let k = 1; k <= 6; k++) stem.push([(rand() - 0.5) * 0.02, lerp(joinY, NODE_Y - 0.06, k / 6)]);
      veins.push(stem);
      return veins;
    }
  }

  F.parts.push(FaceMotion);
})();
