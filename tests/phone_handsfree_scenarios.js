// The hands-free scenarios (#1970) that tests/phone_handsfree_harness.js plays on the real phone page. Each gets `h`:
// the fake mic (block, blocks), the socket (hear), the PC's answers to /api/voice, the DOM and a clock that moves
// 100 ms with each block of sound.
"use strict";

async function sentence(h, level = 0.3, room = 0.002) {
  h.blocks(4, room);
  h.blocks(8, level);   // "ARVEX, what's the time?" (0.8 s)
  h.blocks(12, room);   // 1.2 s of quiet: ends it
  await h.settle();
}

// ARVEX answers a request: thinking, then its voice played on the phone, then idle.
async function reply(h) {
  h.hear({ type: "state", state: "thinking" });
  h.blocks(5, 0.3);  // the mic is muted: nothing here may be sent
  h.hear({ type: "state", state: "speaking" });
  h.hear({ type: "speak", id: "a", url: "/api/audio/good" });
  await h.settle();
  h.blocks(10, 0.4);  // ARVEX's own voice, loud in the room
  h.sources.at(-1).onended();
  h.hear({ type: "state", state: "idle" });
  await h.settle();
}

const toggles = (h) => h.els.listen.listeners.click.forEach((fn) => fn({}));

module.exports = {
  async follow(h) {
    h.blocks(10, 0.002);                       // the room
    h.answers.push({ ok: true, text: "what's the time" });
    await sentence(h);                         // "ARVEX, what's the time?"
    await reply(h);
    h.blocks(10, 0.002);                       // the echo tail, then the follow-up window is open
    h.answers.push({ ok: true, text: "and tomorrow" });
    await sentence(h);                         // "And tomorrow?" without the wake word
    await reply(h);
    h.blocks(30, 0.002);                       // 3 s of quiet: past the 2 s window
    h.answers.push({ ok: true, text: "what's the weather" });
    await sentence(h);                         // so this one needs "ARVEX" again
    await reply(h);
    h.blocks(10, 0.002);
    h.els.error.hidden = true;
    h.answers.push({ ok: true, text: "" });    // a sound in the window with no words in it
    await sentence(h);
    h.note();
  },
  async cough(h) {                             // follow_up 6 s
    h.blocks(10, 0.002);
    h.answers.push({ ok: true, text: "what's the time" });
    await sentence(h);
    await reply(h);
    h.blocks(5, 0.002);
    h.blocks(5, 0.3);                          // a cough in the window: no words
    h.blocks(8, 0.002);
    await h.settle();
    h.answers.push({ ok: true, text: "and tomorrow" });
    await sentence(h);                         // the real follow-up, a second later
  },
  async hidden(h) {
    h.blocks(10, 0.002);
    h.answers.push({ ok: true, text: "what's the time" });
    await sentence(h);
    h.hear({ type: "state", state: "thinking" });
    h.document.visibilityState = "hidden";    // the phone locked while ARVEX answers
    h.fire("visibilitychange");
    h.hear({ type: "state", state: "speaking" });
    h.hear({ type: "state", state: "idle" });
    h.blocks(300, 0.002);                      // back much later
    h.document.visibilityState = "visible";
    h.fire("visibilitychange");
    await h.settle();
    h.blocks(10, 0.002);
    h.answers.push({ ok: true, text: "the TV" });
    await sentence(h);
  },
  async early(h) {                             // the reply's first word plays before the HTTP answer
    h.blocks(10, 0.002);
    h.answers.push({ ok: true, text: "what's the time" });
    h.duringFetch(async () => {
      h.hear({ type: "state", state: "speaking" });
      h.hear({ type: "speak", id: "a", url: "/api/audio/good" });
      await h.settle();
    });
    await sentence(h);
    await h.settle();                          // the answer comes after the first word
    h.sources.at(-1).onended();
    h.blocks(30, 0.002);                       // 3 s on, the reply's second sentence
    h.hear({ type: "speak", id: "b", url: "/api/audio/good" });
    await h.settle();
    h.sources.at(-1).onended();
    h.hear({ type: "state", state: "idle" });
    await h.settle();
  },
  async echo(h) {
    h.blocks(10, 0.002);
    h.answers.push({ ok: true, text: "play some music" });
    await sentence(h);
    h.hear({ type: "state", state: "thinking" });
    h.blocks(20, 0.4);                         // loud while thinking
    h.hear({ type: "state", state: "speaking" });
    h.blocks(20, 0.4);                         // and while speaking
    h.hear({ type: "state", state: "idle" });
    h.blocks(3, 0.4);                          // the last 300 ms of its voice in the room: mostly within the tail
    h.blocks(12, 0.002);
    await h.settle();
  },
  async noisy(h) {
    h.blocks(30, 0.002);                       // a quiet room
    await sentence(h, 0.3);                    // one normal sentence
    h.marks.fan = h.now();
    h.blocks(200, 0.08);                       // then a fan at a steady level, 20 s
    await h.settle();
    await sentence(h, 0.5, 0.08);              // and a sentence over the fan
  },
  async long(h) {
    h.blocks(30, 0.002);
    for (let i = 0; i < 5; i++) {              // 7.5 s of talk: words with dips between, and a 400 ms breath
      for (let j = 0; j < 3; j++) { h.block(0.3); h.block(0.3); h.block(0.05); }
      h.blocks(4, 0.002);
      h.blocks(2, 0.3);
    }
    h.blocks(12, 0.002);
    await h.settle();
  },
  async fluent(h) {
    h.blocks(30, 0.002);
    h.answers.push({ ok: true, text: "text Mum that I'll be late because" });
    for (let i = 0; i < 10; i++) {             // 8 s of fluent speech: the dips between words stay at speech level
      for (const level of [0.12, 0.09, 0.05, 0.10, 0.07, 0.04, 0.11, 0.08]) h.block(level);
    }
    h.marks.end = h.now();
    h.blocks(12, 0.002);
    await h.settle();
    await reply(h);
    h.blocks(5, 0.002);
    h.answers.push({ ok: true, text: "and tomorrow" });
    await sentence(h, 0.1);                    // a follow-up at normal volume, at once
  },
  async lock(h) {
    h.document.visibilityState = "hidden";
    h.fire("visibilitychange");
    await h.settle();
    h.document.visibilityState = "visible";
    h.fire("visibilitychange");
    await h.settle();
    toggles(h);                                // Hands-free off
    await h.settle();
    toggles(h);                                // and on again
    await h.settle();
    const nowhere = { closest: () => null };
    h.fire("keydown", { key: "h", repeat: true, target: nowhere });  // H held down
    h.fire("keydown", { key: "h", target: { closest: (s) => (s.includes("select") ? {} : null) } });  // in a list
    await h.settle();
  },
};
module.exports.voice = async (h) => {           // "ARVEX, turn off hands-free", then on again, said to the PC
  h.hear({ type: "hands_free", on: false });
  await h.settle();
  h.marks.chip = h.els.listen.textContent;
  await sentence(h);                           // heard nowhere: the mic is off
  h.hear({ type: "hands_free", on: true });
  await h.settle();
  await sentence(h);
};
module.exports["lock-refused"] = module.exports.lock;
module.exports.off = async () => {};
