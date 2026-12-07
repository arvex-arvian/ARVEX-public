// Drives web/phone/events.js (#1099) in node; usage: node phone_events_harness.js <path to events.js>
// Records events with the link up, then 60 with it down, then reconnects and unpairs; prints what was sent as JSON.
"use strict";
globalThis.window = globalThis; require(process.argv[2]);
let online = true, clock = 1000;
const sent = [];
const ev = ArvexPhoneEvents.create({ send: (m) => { if (online) sent.push(m); return online; }, now: () => clock });
ev.record("audio_start");
ev.record("ws_reconnect", { code: 1006, offline_s: 3.04, reason: "y".repeat(60), text: "never sent" });
const live = sent.length;
online = false;
for (let i = 0; i < 60; i++) { clock += 10; ev.record("audio_interrupted", { reason: `n${i}` }); }
const queued = ev.size();
clock += 5000;
online = true;
ev.flush();
const flushed = sent.slice(live);
online = false;
ev.record("page_hidden");
ev.clear();  // unpaired
online = true;
ev.flush();
console.log(JSON.stringify({ first: sent.slice(0, live), queued, flushed, after: sent.length - live - flushed.length }));
