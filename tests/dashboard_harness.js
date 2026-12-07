// Drives web/phone/dashboard.js in node with a tiny fake DOM and fake timers, and prints what happened as JSON.
// Used by tests/test_phone_dashboard_js.py; usage: node dashboard_harness.js <path to dashboard.js> <scenario>
"use strict";

class El {
  constructor() { this.children = []; this.textContent = ""; this.hidden = false; this.disabled = false; this.className = ""; }
  append(...kids) { this.children.push(...kids); }
  replaceChildren() { this.children = []; }
  text() { return [this.textContent, ...this.children.map((c) => c.text())].filter(Boolean).join(" | "); }
}

globalThis.window = globalThis;
require(process.argv[2]);

const els = {};
const byId = (id) => (els[id] ||= new El());
for (const id of ["dash-live", "dash-offline"]) byId(id).hidden = true;

const timers = [];
let visible = true;
let calls = 0;
const sent = [];
let reply = () => ({ ok: true, status: 200, json: async () => ({}) });
let clock = Date.UTC(2026, 0, 1, 12, 0, 0);

const dash = ArvexDashboard.create({
  byId, createElement: () => new El(),
  fetch: async (url, opts) => { calls++; sent.push({ url, auth: opts.headers.Authorization }); return reply(); },
  getToken: () => "tok", sendStopAll: () => { sent.push("stop_all"); return stopOk; },
  isPageVisible: () => visible, now: () => clock,
  setTimeout: (fn, ms) => { timers.push({ fn, ms, live: true }); return timers.length; },
  clearTimeout: (id) => { if (timers[id - 1]) timers[id - 1].live = false; },
});
let stopOk = true;

const LIVE = {
  online: true, paused: false, battery: { percent: 80, plugged_in: true }, cpu: 12.3, memory: 56,
  jobs: [{ label: "<b>build</b>", status: "running", age: 90 }], watchers: [], recent_actions: [],
};
const ok = (data) => () => ({ ok: true, status: 200, json: async () => data });
const out = (extra = {}) => console.log(JSON.stringify({
  liveHidden: byId("dash-live").hidden, offlineHidden: byId("dash-offline").hidden,
  title: byId("dash-offline-title").textContent, time: byId("dash-offline-time").textContent,
  battery: byId("dash-battery").textContent, cpu: byId("dash-cpu").textContent,
  jobs: byId("dash-jobs").text(), watchers: byId("dash-watchers").text(), actions: byId("dash-actions").text(), speed: byId("dash-speed").text(),
  paused: byId("dash-paused").textContent, pausedHidden: byId("dash-paused").hidden, stopDisabled: byId("dash-stop").disabled,
  note: byId("dash-note").textContent, sent, calls, pending: timers.filter((t) => t.live && t.ms === ArvexDashboard.REFRESH_MS).length,
  ...extra,
}));

(async () => {
  const scenario = process.argv[3];
  if (scenario === "live_and_empty") {
    reply = ok(LIVE);
    await dash.open();
    out();
  } else if (scenario === "slow_replies") {
    reply = ok({ ...LIVE, speed: [{ time: "10:42:01", total: 4.2, slow: true, reason: "<i>The AI service took 3.1 s</i>" }] });
    await dash.open();
    out();
  } else if (scenario === "no_jobs") {
    reply = ok({ ...LIVE, jobs: [], battery: null });
    await dash.open();
    out();
  } else if (scenario === "offline_hides_numbers") {
    reply = ok(LIVE);
    await dash.open();
    reply = () => { throw new Error("network"); };
    clock += 30000;
    timers.filter((t) => t.live && t.ms === ArvexDashboard.REFRESH_MS)[0].fn();
    await new Promise((r) => setImmediate(r));
    out();
  } else if (scenario === "offline_first") {
    reply = () => ({ ok: false, status: 502, json: async () => ({}) });
    await dash.open();
    out();
  } else if (scenario === "unpaired") {
    reply = () => ({ ok: false, status: 401, json: async () => ({}) });
    await dash.open();
    out();
  } else if (scenario === "stop_then_paused") {
    reply = ok(LIVE);
    await dash.open();
    dash.stop();
    const before = byId("dash-note").textContent;
    dash.setPaused(true);
    dash.stop();  // a second tap while paused sends nothing
    out({ before });
  } else if (scenario === "stop_offline") {
    stopOk = false;
    reply = ok(LIVE);
    await dash.open();
    dash.stop();
    out();
  } else if (scenario === "hidden_page_stops_polling") {
    reply = ok(LIVE);
    await dash.open();
    const pendingOpen = timers.filter((t) => t.live && t.ms === ArvexDashboard.REFRESH_MS).length;
    visible = false;
    dash.visibilityChanged();
    const pendingHidden = timers.filter((t) => t.live && t.ms === ArvexDashboard.REFRESH_MS).length;
    const callsHidden = calls;
    visible = true;
    await dash.visibilityChanged();
    out({ pendingOpen, pendingHidden, callsHidden });
  } else if (scenario.startsWith("report_")) {  // #2167: the "Report a problem" button's post and its answer
    const replies = {
      report_saved: ok({ ok: true, message: "Saved. I'll look at it." }),
      report_too_soon: () => ({ ok: false, status: 429, json: async () => ({ ok: false, message: "A report was saved a moment ago." }) }),
      report_not_json: () => ({ ok: false, status: 401, json: async () => { throw new SyntaxError("not json"); } }),
      report_offline: () => { throw new Error("network"); },
    };
    reply = replies[scenario] || ok({ ok: true, message: "Saved. I'll look at it." });
    const first = dash.report();
    const busyDuring = byId("dash-report").disabled;
    const second = scenario === "report_double_tap" ? await dash.report() : null;
    const result = await first;
    out({ result, second, busyDuring, reportDisabled: byId("dash-report").disabled });
  } else if (scenario === "closed_stops_polling") {
    reply = ok(LIVE);
    await dash.open();
    dash.close();
    out();
  }
})();
