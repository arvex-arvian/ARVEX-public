// Builds a face design from its split parts (#1780) in node with a no-op canvas and draws a few frames in each
// state, so a name the moved drawing code needs and no longer has fails here. Used by tests/test_web_split.py;
// usage: node face_draw_harness.js <design name> <head.js and the design's parts, in load order>
"use strict";

const noop = () => {};
const ctx = new Proxy({}, {
  get: (target, key) => {
    if (key in target) return target[key];
    if (key === "createRadialGradient") return () => ({ addColorStop: noop });
    if (key === "createImageData") return (w, h) => ({ data: new Uint8ClampedArray(w * h * 4) });
    return noop;
  },
  set: (target, key, value) => { target[key] = value; return true; },
});
const canvas = () => ({ clientWidth: 320, clientHeight: 240, width: 0, height: 0, getContext: () => ctx });

globalThis.window = globalThis;
globalThis.document = { hidden: false, createElement: canvas };
globalThis.matchMedia = () => ({ matches: false });
globalThis.addEventListener = noop;
globalThis.removeEventListener = noop;
globalThis.requestAnimationFrame = noop;
globalThis.Path2D = class { moveTo() {} lineTo() {} closePath() {} };

const [name, ...parts] = process.argv.slice(2);
for (const path of parts) require(path);
const face = new window.ArvexFaces[name](canvas());
const drawn = [];
for (const state of ["idle", "listening", "thinking", "speaking"]) {
  face.setState(state);
  face.setMicLevel(0.6);
  face.setSpeechLevel(0.8);
  face.smoothMic = 0.6;  // frame() eases these in; draw() reads them
  face.smoothSpeech = 0.8;
  face.intro = 1;
  face.time += 1.3;
  face.draw();
  drawn.push(state);
}
face.destroy();
process.stdout.write(JSON.stringify({ drawn }) + "\n", () => process.exit(0));
