// Runs web/app-theme.js (#1239) in node with a fake body and face, applies good, bad and null palettes, and
// prints what reached the page's CSS and the face as JSON for tests/test_web_theme.py.
// usage: node app_theme_harness.js <web/app-theme.js>
"use strict";

globalThis.window = globalThis;
const warned = [];
console.warn = (text) => warned.push(text);
require(require("path").resolve(process.argv[2]));

const css = {};
const body = { style: { setProperty: (k, v) => { css[k] = v; }, removeProperty: (k) => { delete css[k]; } } };
const palettes = [];
const theme = window.ArvexApp.theme.create({ body, face: { setPalette: (p) => palettes.push(p) } });

const GOOD = { primary: "#1f8cf0", secondary: "#22e6a0", listen: "#4dffc4", think: "#ffb04a",
               speak: "#3cb4ff", core: "#2ee89a", glow: "#7affd9", background: "#04120f" };
const step = (palette) => {
  const before = palettes.length;
  const ok = theme.apply(palette);
  return { ok, css: Object.assign({}, css), face: palettes.length > before ? palettes[palettes.length - 1] : "untouched" };
};
const out = {};
out.good = step(GOOD);
out.missingSlot = step(Object.assign({}, GOOD, { glow: undefined }));
out.upperCase = step(Object.assign({}, GOOD, { primary: "#1F8CF0" }));
out.named = step(Object.assign({}, GOOD, { speak: "red" }));
out.injected = step(Object.assign({}, GOOD, { background: "#04120f; background: url(x)" }));
out.shortHex = step(Object.assign({}, GOOD, { core: "#fff" }));
out.notObject = step("blue-green");
out.missing = step(undefined);
out.off = step(null);
out.warned = warned.length;
process.stdout.write(JSON.stringify(out) + "\n");
