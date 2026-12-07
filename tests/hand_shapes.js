// Made-up MediaPipe hand landmarks, shared by hand_harness.js (the gesture rules) and hand_glue_harness.js (hq-hand.js).
"use strict";

// 21 landmarks around a palm at (cx, cy); the hand is 0.2 of the frame tall (wrist to middle knuckle)
const XS = [-0.06, -0.02, 0.02, 0.06];  // index, middle, ring, little finger
function hand(kind, cx, cy) {
  const p = Array.from({ length: 21 }, () => ({ x: cx, y: cy }));
  p[0] = { x: cx, y: cy + 0.1 };
  XS.forEach((o, k) => {
    const b = 5 + 4 * k;              // knuckle, middle joint, top joint, tip
    p[b] = { x: cx + o, y: cy - 0.1 };
    p[b + 1] = { x: cx + o * 1.3, y: cy - 0.18 };
    if (kind === "open") { p[b + 2] = { x: cx + o * 1.6, y: cy - 0.24 }; p[b + 3] = { x: cx + o * 1.9, y: cy - 0.3 }; }
    if (kind === "bunch") { p[b + 2] = { x: cx + o * 0.6, y: cy - 0.2 }; p[b + 3] = { x: cx + o * 0.1, y: cy - 0.22 }; }
    if (kind === "fist") { p[b + 2] = { x: cx + o * 1.5, y: cy - 0.08 }; p[b + 3] = { x: cx + o * 1.5, y: cy - 0.02 }; }
  });
  if (Array.isArray(kind)) {          // ["mix", a] = part way from a five-finger pinch (0) to an open hand (1)
    const A = hand("bunch", cx, cy), B = hand("open", cx, cy), a = kind[1];
    return A.map((q, i) => ({ x: q.x + (B[i].x - q.x) * a, y: q.y + (B[i].y - q.y) * a }));
  }
  if (kind === "flat") {              // a flat hand, fingers together and straight, thumb along the side (a swiping hand)
    XS.forEach((o, k) => { const b = 5 + 4 * k, w = o * 0.3; p[b] = { x: cx + w, y: cy - 0.1 }; p[b + 1] = { x: cx + w, y: cy - 0.18 };
      p[b + 2] = { x: cx + w, y: cy - 0.24 }; p[b + 3] = { x: cx + w, y: cy - 0.3 }; });
    p[4] = { x: cx - 0.07, y: cy - 0.1 }; return p;
  }
  p[4] = kind === "open" ? { x: cx - 0.15, y: cy - 0.02 } : kind === "bunch" ? { x: cx - 0.005, y: cy - 0.215 } : { x: cx - 0.1, y: cy + 0.04 };
  return p;
}

module.exports = { hand };
