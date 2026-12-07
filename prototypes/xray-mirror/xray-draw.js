/* X-ray mirror drawing (#2190): the bones from xray.js drawn as a glowing X-ray over a dark (later: dimmed mirror)
   background. Points are MediaPipe's normalised {x, y, z} objects or [x, y] pairs (0..1); the view is mirrored,
   like looking in a mirror. No camera, no network: drawScene only draws what it is given. */
(function (global) {
  "use strict";
  const BONE = "rgba(220, 240, 255, 0.92)";
  const GLOW = "rgba(120, 200, 255, 0.8)";
  const BG = "#02060c";

  // Normalised point to canvas pixels, mirrored left-right.
  function px(p, w, h) { return [(1 - p[0]) * w, p[1] * h]; }

  // One bone: a thick rounded line with a lighter core and a knob at each end.
  function bone(ctx, a, b, width) {
    ctx.lineCap = "round";
    ctx.lineWidth = width;
    ctx.strokeStyle = BONE;
    ctx.beginPath(); ctx.moveTo(a[0], a[1]); ctx.lineTo(b[0], b[1]); ctx.stroke();
    for (const [x, y] of [a, b]) {
      ctx.beginPath(); ctx.arc(x, y, width * 0.62, 0, Math.PI * 2); ctx.fillStyle = BONE; ctx.fill();
    }
  }

  function drawHand(ctx, hand, w, h) {
    const bones = global.xray.handBones(hand);
    if (!bones.length) return 0; // a partial hand (under 21 points) draws nothing instead of stopping the frame
    const points = hand.map(global.xray.xy); // {x, y, z} objects or [x, y] pairs, as [x, y]
    const span = Math.hypot((points[0][0] - points[9][0]) * w, (points[0][1] - points[9][1]) * h) || 1;
    bone(ctx, px(points[0], w, h), px(points[1], w, h), span * 0.09); // the wrist's carpals, up to the thumb's base
    for (const b of bones) {
      const width = span * (b.bone === "metacarpal" ? 0.085 : b.bone === "distal phalanx" ? 0.055 : 0.07);
      bone(ctx, px(b.a, w, h), px(b.b, w, h), width);
    }
    return bones.length;
  }

  // The skull: cranium, cheek line, jaw, eye sockets and nose, all in the box skullBox gives (mirrored).
  function drawSkull(ctx, face, w, h) {
    const box = global.xray.skullBox(face.map(global.xray.xy).map((p) => [p[0] * w, p[1] * h]));
    if (!box) return false;
    ctx.save();
    ctx.translate(w - box.cx, box.cy);
    ctx.rotate(-box.tilt);
    const W = box.width, H = box.height;
    ctx.lineWidth = Math.max(2, W * 0.035);
    ctx.strokeStyle = BONE;
    ctx.fillStyle = "rgba(200, 230, 255, 0.12)";
    ctx.beginPath(); ctx.ellipse(0, -H * 0.12, W * 0.5, H * 0.4, 0, 0, Math.PI * 2); ctx.fill(); ctx.stroke();
    ctx.beginPath(); // the jaw
    ctx.moveTo(-W * 0.36, H * 0.1);
    ctx.quadraticCurveTo(-W * 0.3, H * 0.46, 0, H * 0.5);
    ctx.quadraticCurveTo(W * 0.3, H * 0.46, W * 0.36, H * 0.1);
    ctx.stroke();
    ctx.fillStyle = BG; // eye sockets and nose are holes
    for (const side of [-1, 1]) {
      ctx.beginPath(); ctx.ellipse(side * W * 0.19, 0, W * 0.13, H * 0.085, 0, 0, Math.PI * 2); ctx.fill(); ctx.stroke();
    }
    ctx.beginPath(); ctx.moveTo(0, H * 0.08); ctx.lineTo(-W * 0.06, H * 0.2); ctx.lineTo(W * 0.06, H * 0.2);
    ctx.closePath(); ctx.fill(); ctx.stroke();
    for (let i = -3; i <= 3; i++) { // teeth
      ctx.beginPath(); ctx.moveTo(i * W * 0.05, H * 0.3); ctx.lineTo(i * W * 0.05, H * 0.38); ctx.stroke();
    }
    ctx.restore();
    return true;
  }

  // Draws a whole frame and says what it drew: {bones, skull}.
  function drawScene(ctx, scene, w, h) {
    ctx.fillStyle = BG;
    ctx.fillRect(0, 0, w, h);
    ctx.shadowColor = GLOW;
    ctx.shadowBlur = 18;
    let bones = 0;
    for (const hand of scene.hands || []) bones += drawHand(ctx, hand, w, h);
    const skull = scene.face ? drawSkull(ctx, scene.face, w, h) : false;
    ctx.shadowBlur = 0;
    return { bones, skull };
  }

  global.xrayDraw = { drawScene, px };
})(typeof window !== "undefined" ? window : globalThis);
