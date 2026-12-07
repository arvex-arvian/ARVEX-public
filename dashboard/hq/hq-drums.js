"use strict";
// HQ's DRUMS tab (#2168): tells you how to open the drum studio (#1275). ARVEX opens Air Drums as a file in Chrome or
// Edge on its own PC (drum_studio.py), not from a web address, so an HQ page has nothing to link to: the card shows
// the words to say instead. It makes no requests, and the camera never starts from HQ.
function drumsInit(root) {
  const box = root || document.getElementById("v-drums");
  if (!box) return null;
  box.replaceChildren();
  const make = (tag, text, cls) => { const e = document.createElement(tag); if (text) e.textContent = text; if (cls) e.className = cls; return e; };
  const card = make("div", "", "drums-card");
  const say = make("p", "\"ARVEX, open drum studio\"", "drums-say");
  card.append(make("h2", "DRUM STUDIO"),
    make("p", "Air Drums with record and loop. It opens on the PC running ARVEX, in Chrome or Edge. Say:"),
    say,
    make("p", "Not from a phone or another computer: the drum studio runs only on that PC.", "drums-note"),
    make("p", "The camera stays off until you press Start camera on the drum page. The keys play without it.", "drums-note"));
  box.append(card);
  return say.textContent;
}
globalThis.HQ_DRUMS = { drumsInit };
