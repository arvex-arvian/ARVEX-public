/* X-ray mirror geometry (#1931): where the bones go, from MediaPipe's landmarks. Pure functions, no camera, no
   drawing state, so a test page can check them. Our own simple drawings (no anatomy model files yet).
   Points are MediaPipe's {x, y, z} objects (or [x, y] pairs); outputs use [x, y] pairs.
   Hand: MediaPipe's 21 hand points; each finger has a metacarpal and phalanges, joined at the knuckles.
   Face: MediaPipe Face Landmarker's 478 points; the skull is placed from the outer eye corners (33, 263),
   the forehead (10) and the chin (152). */
(function (global) {
  "use strict";
  const FINGERS = {
    thumb: [1, 2, 3, 4], index: [5, 6, 7, 8], middle: [9, 10, 11, 12], ring: [13, 14, 15, 16], little: [17, 18, 19, 20],
  };
  // The points MediaPipe's JS landmarkers return are {x, y, z} objects; [x, y] pairs are accepted too.
  const xy = (p) => (Array.isArray(p) ? [p[0], p[1]] : [p.x, p.y]);
  // Landmark indices the skull reads; the length guard follows this list.
  const SKULL_POINTS = { eyeL: 33, eyeR: 263, top: 10, chin: 152 };
  const SKULL_MIN_LENGTH = Math.max(...Object.values(SKULL_POINTS)) + 1;
  const BONE_NAMES = ["metacarpal", "proximal phalanx", "middle phalanx", "distal phalanx"];

  // Bone segments for one hand: [{finger, bone, a: [x, y], b: [x, y]}], wrist (0) to each knuckle, then joint to joint.
  // The thumb has no middle phalanx: its three bones are metacarpal (from its base joint), proximal and distal.
  function handBones(points) {
    if (!points || points.length < 21) return [];
    const out = [];
    for (const [finger, chain] of Object.entries(FINGERS)) {
      // A finger's metacarpal runs from the wrist (0) to its knuckle; the thumb's starts at its base joint (1).
      const joints = finger === "thumb" ? chain : [0, ...chain];
      const names = finger === "thumb" ? ["metacarpal", "proximal phalanx", "distal phalanx"] : BONE_NAMES;
      for (let i = 0; i < joints.length - 1; i++) {
        out.push({ finger, bone: names[i], a: xy(points[joints[i]]), b: xy(points[joints[i + 1]]) });
      }
    }
    return out;
  }

  // The skull's box on screen: centre, size and tilt from the face, so it turns and grows with the head.
  // tilt is the eye line's angle in the points as given: if the mirror view flips x, flip the points once before calling.
  function skullBox(face) {
    if (!face || face.length < SKULL_MIN_LENGTH) return null;
    const [l, r, top, chin] = [SKULL_POINTS.eyeL, SKULL_POINTS.eyeR, SKULL_POINTS.top, SKULL_POINTS.chin]
      .map((i) => xy(face[i]));
    const eyeW = Math.hypot(r[0] - l[0], r[1] - l[1]);
    const tilt = Math.atan2(r[1] - l[1], r[0] - l[0]);
    const height = Math.hypot(chin[0] - top[0], chin[1] - top[1]) * 1.25; // the cranium sits above the forehead mark
    return {
      cx: (top[0] + chin[0]) / 2, cy: (top[1] + chin[1]) / 2 - height * 0.08,
      width: eyeW * 2.1, height, tilt,
    };
  }

  global.xray = { handBones, skullBox, xy, FINGERS };
})(typeof window !== "undefined" ? window : globalThis);
