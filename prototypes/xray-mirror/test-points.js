/* Test points for the X-ray mirror (#2190): one open right hand and a face, in MediaPipe's normalised [x, y],
   so the page can be checked with no camera. Made up by hand, not taken from anyone's footage. */
(function (global) {
  "use strict";
  const hand = [
    [0.30, 0.80], // wrist
    [0.35, 0.76], [0.39, 0.71], [0.42, 0.66], [0.45, 0.62], // thumb
    [0.34, 0.62], [0.35, 0.55], [0.355, 0.50], [0.36, 0.46], // index
    [0.30, 0.61], [0.30, 0.53], [0.30, 0.48], [0.30, 0.43], // middle
    [0.26, 0.62], [0.25, 0.55], [0.245, 0.50], [0.24, 0.46], // ring
    [0.22, 0.65], [0.20, 0.60], [0.19, 0.57], [0.18, 0.54], // little
  ];
  // Only points 10, 33, 152 and 263 are read (xray.js SKULL_POINTS); the rest just fill out the 478.
  const face = Array.from({ length: 478 }, () => [0.62, 0.40]);
  face[33] = [0.56, 0.36]; // outer eye corners
  face[263] = [0.68, 0.37];
  face[10] = [0.62, 0.24]; // forehead
  face[152] = [0.615, 0.55]; // chin
  global.xrayTestScene = { hands: [hand], face };
})(typeof window !== "undefined" ? window : globalThis);
