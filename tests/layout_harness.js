// Drives web/layout.js in node with a tiny fake DOM and prints what happened as JSON.
// Used by tests/test_web_layout.py; usage: node layout_harness.js <path to layout.js> <scenario JSON>
// The scenario is {url, faded: [opacity, ...], steps: [["apply", msg], ["toggle"], ["mic", v], ["speech", v]]}.
"use strict";

const scenario = JSON.parse(process.argv[3]);
const writes = [];
const animated = [];
const halo = { style: { setProperty(name, value) { writes.push([name, value]); } } };
const faded = (scenario.faded || []).map((opacity, i) => ({
  opacity, animate(frames, options) { animated.push({ i, frames, duration: options.duration }); },
}));
const body = { dataset: {} };
const view = { getComputedStyle: (el) => ({ opacity: String(el.opacity) }) };
const doc = {
  body,
  defaultView: view,
  getElementById: (id) => (id === "state-halo" ? halo : null),
  querySelectorAll: () => faded,
};
globalThis.window = globalThis;
require(process.argv[2]);

const sent = [];
const changes = [];
const layout = window.ArvexLayout.create({ doc, url: scenario.url === undefined ? null : scenario.url,
  send: (msg) => sent.push(msg), onChange: (name) => changes.push(name) });
const after = [];
for (const [kind, arg] of scenario.steps || []) {
  if (kind === "apply") layout.apply(arg);
  else if (kind === "toggle") layout.toggle();
  else if (kind === "mic") layout.mic(arg);
  else if (kind === "speech") layout.speech(arg);
  after.push(layout.layout);
}
process.stdout.write(JSON.stringify({ first: changes[0], layout: layout.layout, body: body.dataset.layout,
  after, sent, changes, writes, animated }));
