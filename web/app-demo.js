/* Preview without a backend (/?demo, ?state=, ?confirm=, ?card=, ?alerts=, and &theme= with any of them), for app.js
 * (moved out of app.js, #1780). */
(function () {
"use strict";

// The ui-designer's proposed palettes (#1239), only for the preview Dilshan picks from: ?demo&theme=blue-green.
// Their one home is arvex/themes.py; tests/test_themes.py checks this copy matches it.
const PREVIEW_THEMES = new Map(Object.entries({
  //               primary    secondary  listen     think      speak      core       glow       background
  "blue-green":    ["#1f8cf0", "#22e6a0", "#4dffc4", "#ffb04a", "#3cb4ff", "#2ee89a", "#7affd9", "#04120f"],
  "blue-purple":   ["#4a74ff", "#a45cff", "#c590ff", "#ffb04a", "#6c8cff", "#b35cff", "#c9a8ff", "#09071c"],
  "burgundy-gold": ["#d8445f", "#ffc45a", "#ff6f8a", "#ffd27a", "#ee5a74", "#ffb347", "#ffd9a0", "#14050b"],
  "white-rose":    ["#8a93a6", "#ff7aa2", "#ffb3c8", "#ffb04a", "#f4f6ff", "#ff6f96", "#ffd6e2", "#100709"],
}).map(([key, hex]) => [key, Object.fromEntries(
  ["primary", "secondary", "listen", "think", "speak", "core", "glow", "background"].map((slot, i) => [slot, hex[i]]))]));

function create({ params, handle, face, theme, listCard, setLink }) {
  if (params.has("theme")) {  // an unknown name keeps today's look, like a bad ?face=
    const key = params.get("theme");
    if (PREVIEW_THEMES.has(key)) theme.apply(PREVIEW_THEMES.get(key));
    else console.warn(`ARVEX: no preview theme called "${key}"; there are ${[...PREVIEW_THEMES.keys()].join(", ")}`);
  }
  const order = ["idle", "listening", "thinking", "speaking"];
  let n = 0;
  let listenSince = 0;
  const show = (state) => {
    listenSince = performance.now();
    handle({ type: "state", state });
  };
  show(params.get("state") || order[0]);
  if (params.has("confirm")) {  // /?confirm=strong (or ?confirm=1) opens a sample card, with a running action and job
    handle({ type: "confirm", id: "demo", tier: params.get("confirm") === "strong" ? "strong" : "confirm",
             summary: "Shut down the PC", timeout: 10 });
    handle({ type: "state", state: "listening", detail: "confirm" });
    handle({ type: "action", id: "a1", tool: "open_app", text: "Opening Chrome", status: "running" });
    handle({ type: "job", id: "j1", kind: "command", title: "the build", status: "running", running: 2 });
  }
  if (params.get("card") === "list") {  // /?card=list opens a sample list card that stays up, for QA without a mic
    const open = ["oat milk", "eggs", "bread", "coffee", "basmati rice", "tinned tomatoes",
      "washing-up liquid, the lemon one from the big Tesco", "spinach", "yoghurt"];
    listCard.show({ type: "list", name: "shopping", changed: "coffee", items: [
      ...open.map((text) => ({ text, done: false })),
      { text: "batteries", done: true }, { text: "bin bags", done: true },
    ] }, { sticky: true });
  }
  if (params.get("card") === "speed") {  // /?card=speed: a sample reply speed card on a slow day, for QA
    const week = [["Wed", 1.6], ["Thu", 1.9], ["Fri", 1.7], ["Sun", 1.8], ["Mon", 1.7], ["Tue", 1.8]];
    listCard.show({ type: "list", kind: "bars", name: "Today 2.6 s", label: "Reply speed · first word", ref: 1.8,
      note: "Last 7 days 1.8 s · slowest: the voice", slow: true, items: [
        ...week.map(([text, value]) => ({ text, value, today: false })), { text: "Today", value: 2.6, today: true },
      ] }, { sticky: true });
  }
  if (params.get("card") === "call") {  // /?card=call: a sample call card that walks through all five stages, for QA
    const call = { type: "call", id: "demo", who: "Luigi's", goal: "Table for 3, 7pm tonight" };
    const steps = [
      { stage: "dialing" },
      { stage: "on_call", lines: [["ARVEX", "Hello, I'm calling for Dilshan about a table."]] },
      { stage: "ended", summary: "7 is full, 8 is free", outcome: "call_back_needed",
        lines: [["ENDED", "Call back needed"], ["ARVEX", "Shall I take 8pm?"]] },
      { stage: "redial", lines: [["ARVEX", "Calling back for 8pm."]] },
      { stage: "booked", summary: "Table for 3 at 8pm tonight", lines: [["BOOKED", "8pm, table for 3"]] },
    ];
    let step = 0;
    const next = () => handle({ ...call, ...steps[step++ % steps.length] });
    next();
    setInterval(next, 3000);
  }
  if (params.has("alerts")) {  // /?alerts=1, =urgent or =private: sample TV cards and job rows, for QA at 3 m (#84)
    const kind = params.get("alerts");
    const sets = {
      urgent: [["CI failed", "arvex main: tests red", true]],
      private: [[null, null, false], [null, null, true]],  // no title or text: "1 new alert", "2 new alerts"
    };
    const cards = sets[kind] || [["Reminder", "Bins go out tonight", false],
      ["Build finished", "arvex main, all tests passed", false], ["CI failed", "arvex main: tests red", true]];
    let shown = [];
    const play = () => {  // again every 30 s, so the slide in, the drain and the collapse can be watched
      shown.forEach((id) => handle({ type: "alert_dismiss", id }));
      const at = Math.floor(Date.now() / 1000);
      shown = cards.map(([title, text, urgent], i) => {
        const id = `demo-${at}-${i}`;
        handle(title === null ? { type: "alert", id, private: true, count: i + 1, at, urgent }
          : { type: "alert", id, title, text, at, urgent, hold_s: urgent ? 0 : 20 });
        return id;
      });
      if (kind === "urgent") return;
      [["j1", "the tests", "running"], ["j2", "the build", "running"], ["j3", "the backup", "finished"]]
        .forEach(([id, title, status]) => handle({ type: "job", id, title, status, running: 2 }));
    };
    play();
    if (kind !== "urgent") setInterval(play, 30000);
  }
  if (params.has("demo")) setInterval(() => show(order[++n % order.length]), 5000);
  setInterval(() => {
    const t = performance.now() / 1000;
    const wobble = Math.abs(Math.sin(t * 9) * Math.sin(t * 2.3));
    // Stay quiet for a moment after "Go ahead", like a person about to speak.
    const talking = document.body.dataset.state === "listening" && performance.now() - listenSince > 1800;
    face.setMicLevel(talking ? 0.25 + wobble * 0.5 : 0);
    if (document.body.dataset.state === "speaking") face.setSpeechLevel(0.2 + wobble * 0.7);
  }, 33);
  setLink(true);

  return {};
}

(window.ArvexApp = window.ArvexApp || {}).demo = { create };
})();
