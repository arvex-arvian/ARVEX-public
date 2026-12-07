/* The contour face's quality steps and frame pacing, plus the frame loop's fixed tables
 * (moved out of face.js, #1715).
 */
(function () {
  "use strict";

  const F = window.ArvexContour;
  const { TAU } = F;

  // Quality steps, best first: a slow PC gives up a little canvas resolution, then half the
  // particles, and only then the bloom.
  const QUALITY = [
    { scale: 1, lite: false, bloom: true },
    { scale: 0.85, lite: false, bloom: true },
    { scale: 0.7, lite: false, bloom: true },
    { scale: 0.7, lite: true, bloom: true },
    { scale: 0.7, lite: true, bloom: false },
  ];

  /**
   * The quality step for the next second, given this second's frame rate. The face aims for 60 fps
   * whatever the screen's refresh rate (a 120 Hz screen at 70 fps is smooth, not slow). Two seconds
   * under 50 fps in a row step down one step; eight seconds at 57 fps or more step back up. If a step
   * up turns slow again within 12 seconds, the step below becomes the best it tries from then on, so
   * it doesn't keep flipping. `p` keeps the counts between calls.
   */
  function paceStep(p, quality, fps, now) {
    p.slowFor = fps < 50 ? (p.slowFor || 0) + 1 : 0;
    p.smoothFor = fps >= 57 ? (p.smoothFor || 0) + 1 : 0;
    if (p.slowFor >= 2 && quality < QUALITY.length - 1) {
      if (now - (p.raisedAt ?? -1e9) < 12000) p.floor = quality + 1;  // that step up was too much
      p.slowFor = p.smoothFor = 0;
      return quality + 1;
    }
    if (p.smoothFor >= 8 && quality > (p.floor || 0)) {
      p.raisedAt = now;
      p.slowFor = p.smoothFor = 0;
      return quality - 1;
    }
    return quality;
  }

  const EASED = ["bright", "wave", "flow", "core", "rings", "spray", "veins", "land", "spin"];

  // The chest node's sparkles: where each one sits never changes, only how it turns and twinkles.
  const NODE_SPARKS = Array.from({ length: 220 }, (_, k) => {
    const h1 = Math.sin(k * 12.9898) * 43758.5453, h2 = Math.sin(k * 78.233) * 12345.6789;
    return { angle: (h1 - Math.floor(h1)) * TAU, radius: Math.sqrt(h2 - Math.floor(h2)), speed: 0.3 + (k % 5) * 0.1 };
  });

  const SCENE_DPR = 0.6;  // canvas pixels per CSS pixel on the side screens
  // 31 fps while the landscape gathers: 20 fps moved in visible steps on screen 4 (#663 tried it for
  // the startup freeze, #670, and it made no difference there).
  const SCENE_INTRO_FPS = 31;
  const SCENE_IDLE_FPS = 8;  // side screens once the landscape has gathered

  class FacePace {
    /**
     * Keep the face smooth: once a second, pass the frame rate to paceStep, which picks the quality
     * step. Hidden windows don't count.
     */
    pace(now, ms) {
      if (document.hidden || ms > 500) { this.paceFrom = now; this.paceFrames = 0; return; }
      if (!this.paceFrom) { this.paceFrom = now; this.paceFrames = 0; }
      this.paceFrames++;
      if (now - this.paceFrom < 1000) return;
      const fps = (this.paceFrames * 1000) / (now - this.paceFrom);
      this.paceFrom = now;
      this.paceFrames = 0;
      this.fps = fps;
      const level = paceStep(this.paced || (this.paced = {}), this.quality, fps, now);
      if (level !== this.quality) this.setQuality(level);
    }

    setQuality(level) {
      this.quality = level;
      const q = QUALITY[level];
      this.lite = q.lite;
      this.noBloom = this.scene || !q.bloom;
      this.resize();
    }
  }

  F.parts.push(FacePace);
  Object.assign(F, { QUALITY, paceStep, EASED, NODE_SPARKS, SCENE_DPR, SCENE_INTRO_FPS, SCENE_IDLE_FPS });
})();
