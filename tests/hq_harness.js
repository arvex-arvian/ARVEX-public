// Loads dashboard/hq/hq.js in node without a page and prints what its data rules decide, as JSON.
// Used by tests/test_hq_page.py; usage: node hq_harness.js <hq.js> [data.json]
// With a data.json it prints only what each tab says about working and waiting for that file (#1192).
"use strict";
const fs = require("fs");
const path = require("path");
const vm = require("vm");
const { WATCH, hqFiles } = require("./hq_files.js");

const ctx = vm.createContext({ HQ_NO_START: true, console, Date, URL, Number, Math, Set, Map, Object, Array, String, JSON, Promise });
ctx.globalThis = ctx;
for (const f of WATCH) vm.runInContext(fs.readFileSync(path.join(path.dirname(process.argv[2]), f), "utf8"), ctx);  // WATCH's renderer
const loadHq = (context) => { for (const file of hqFiles(path.dirname(process.argv[2]))) vm.runInContext(fs.readFileSync(file, "utf8"), context); };  // core, tabs, hq.js
loadHq(ctx);
const ev = (code) => vm.runInContext(code, ctx);

const ticket = (n, extra = {}) => ({ number: n, title: "t" + n, url: "https://github.com/a/b/issues/" + n, stage: "Waiting",
  owner: "", dev: "", working: [], pr: null, kind: "Feature", priority: false, overdue: false, ...extra });
const setData = (data) => { ctx.__data = data; ev("DATA = __data; failed = false; LIT = working();"); };
const out = {};

// deep links: the voice skill's tab names, v13's names, and the CARDS tab
out.tabs = ev(`["#map", "#live", "#work", "#inbox", "#todo", "#charts", "#earn", "#videos", "#team", "#tickets", "#watch",
  "#tree", "#summary", "#sum", "#cards", "#MAP", "", "#nope", "#usage", "#jobs", "#gallery", "#drums"].map(tabFromHash)`);
out.groupRoles = ev("RG.flatMap(r => r[3])");
out.groupCount = ev("RG.length");

setData({ tickets: [], prs: [], working_now: [], settings: { paused: false, web: "https://gitea.example.ts.net" } });
out.runningIdle = ev("officeState()");
setData({ tickets: [], prs: [], working_now: [], settings: { paused: true } });
out.paused = ev("officeState()");
setData({ tickets: [], prs: [], working_now: [{ role: "Frontend developer" }], settings: { paused: true } });
out.pausedWins = ev("officeState()");
setData({ tickets: [ticket(1, { stage: "Working now", working: ["QA tester"] })], prs: [], working_now: [], settings: {} });
out.busyFromTicket = ev("officeState()");
setData({ tickets: [], prs: [], working_now: [{ role: "Frontend developer", status: "in_progress" }], settings: {} });
out.busy = ev("officeState()");
ev("DATA = null; failed = true;");
out.offline = ev("officeState()");
ev("failed = false;");
out.loading = ev("officeState()");

// roles: named roles light themselves, office names ("Developer") light a department, unknown names light nothing
setData({ tickets: [ticket(2, { working: ["AI engineer", "iOS developer", "Developer", "Nobody"] })], prs: [],
  working_now: [{ role: "QA tester", ref: 2, status: "in_progress", workflow: "Office pipeline" }, { role: "Reviewer" }], settings: {} });
out.litRoles = ev("[...working().roles].sort()");
out.litExtra = ev("working().extra");
out.qaWork = ev("roleWork('qa-tester').map(o => [o.n, o.what])");
out.idleWork = ev("roleWork('approver').length");
out.teamEngineering = ev("teamNow(0).text");
out.teamOps = ev("teamNow(2).text");

// links go only to GitHub or the host the data names
setData({ tickets: [], prs: [], working_now: [], settings: { web: "https://gitea.example.ts.net" } });
out.links = ev(`["https://github.com/a/b", "https://gitea.example.ts.net/a/b/issues/1", "https://evil.example.com/x", "javascript:alert(1)", "http://github.com/a", "nope", ""].map(safeLink)`);

// data age: fresh, amber after 75 min, red after 3 h or when the time is missing
out.ages = ev("[0, 74, 75, 179, 180, null].map(ageLevel)");
out.agoText = ev("[null, 0, 5, 75].map(agoText)");

// every tab that shows data escapes it: a title with HTML in it comes out as text
const bad = "<img src=x onerror=alert(1)>";
const hostile = {
  generated_at: new Date().toISOString(), generated: bad, repo: bad, settings: { web: "https://gitea.example.ts.net", paused: false },
  robots_running: 2, runners: { online: 2, total: 4, names: ["PRIVATE"] }, stages: { Waiting: 1, [bad]: 1 },
  tickets: [ticket(5, { title: bad, owner: bad, dev: bad, working: [bad], stage: "Blocked", kind: bad, eta: bad, priority: true }),
    ticket(8, { title: bad, overdue: true, eta_text: bad })],
  warnings: [bad], baseline: { when: bad, prs_merged: bad, tickets_done: 1, tickets_per_day: 2, per_day_when: bad },
  prs: [{ number: 6, title: bad, url: "https://gitea.example.ts.net/a/b/pulls/6", state: bad, age_hours: 3 }],
  working_now: [{ role: bad, ref: 5, title: bad, url: "javascript:alert(1)", status: bad, group: bad, workflow: bad }],
  slowdowns: [{ role: bad, kind: bad, why: bad }], failures: [{ title: bad, workflows: [bad], url: bad, when: bad }],
  merged_today: [{ number: 7, title: bad, url: "", when: bad }], closed_recent: [{ number: 9, title: bad, url: "javascript:alert(1)", closed: bad, day: bad, kind: bad }], merged_by_day: [{ day: bad, count: 1 }], closed_by_day: [{ day: bad, count: 1 }],
  jobs_by_hour: [{ hour: bad, Building: 1 }], epics: [{ title: bad, done: 1, total: 2, earning: true, eta: bad, url: "" }],
  spend: { budget_week: 400, since_reset: 40, week_reset: bad, next_reset: bad, by_day: [{ day: bad, usd: 1 }, { day: "Tue 3", usd: 2 }],
    by_hour: [{ hour: bad, usd: 1 }], by_group_24h: { [bad]: 1 }, by_role_24h: [{ role: bad, usd: 1 }] },
};
setData(hostile);
ctx.__hist = { snapshots: [], events: {} };
out.rendered = ev(`[liveReal(DATA, "All"), liveReal(DATA, "All", { who: true, pr: true, fail: true, stuck: true }), qTicketsHTML(ticketRows(DATA), "All", "", 1000).html, ticketsHTML(DATA, "all"), teamHTML(DATA),
  earnHTML(DATA), chartsHTML(DATA, __hist), trendHTML(7, __hist), cardMods(DATA).map(cardHTML).join("")].join("\\n")`);
out.linkToEvil = ev(`liveReal(DATA, "All").includes("javascript:")`);

// history.json -> per-day counts, in the browser's own days
const day = (offset, h) => { const d = new Date(2026, 10, 2, h); d.setDate(d.getDate() + offset); return d.toISOString(); };
ctx.__hist = {
  snapshots: [{ t: day(-1, 9), open_tickets: 50 }, { t: day(-1, 20), open_tickets: 55 }, { t: day(0, 8), open_tickets: 60 }],
  events: { pr_merged: { 1: day(0, 9), 2: day(0, 10), 3: day(-2, 9), 4: day(-40, 9) }, ticket_done: { 9: day(-1, 12) },
    jobs: { [day(0, 7)]: { Checking: [3, 1.2], Building: [2, 0.4] } } },
};
ctx.__now = new Date(2026, 10, 2, 12).getTime();
out.series = ev("daySeries(__hist, 3, __now)");

// CARDS: 9 cards in the design's order; the ones with office data say so, the others are marked EXAMPLE DATA
out.cardTitles = ev("MODS.map(m => m[0])");
out.cardsNoData = ev("(() => { const d = DATA; DATA = null; const r = cardMods(null).map(m => m[9]); DATA = d; return r; })()");
setData({ tickets: [ticket(1), ticket(2)], prs: [{ number: 3, state: "Waiting for review" }], working_now: [{ role: "QA tester" }],
  merged_today: [{ number: 4 }], robots_running: 5, runners: { online: 2, total: 4, names: ["DILSHAN-2", "PRIVATE"] }, settings: {}, spend: { budget_week: 100, since_reset: 25, today: 1.5 } });
out.cards = ev("cardMods(DATA).map(m => [m[0], m[9], m[4], m[5]])");
out.cardsHtmlExample = ev("cardMods(DATA).map(cardHTML).filter(h => h.includes('EXAMPLE DATA')).length");
out.spark = ev("[sparkPath([0, 5, 10]), sparkPath([3])]");

// Weekly plan usage (#1411): the dollars never become a percent, only a measured reading shows one
const planView = () => ev(`(() => { const x = { cards: { calendar: { today: "Fri 6 Nov", usage: { line_pct: 81, line: [81], ends: "Sat 10 am" } } } };
  const mods = cardMods(DATA, x), usage = mods.find(m => m[0] === "USAGE"), cal = mods.find(m => m[0] === "CALENDAR");
  return { live: liveReal(DATA, "All"), summary: usageReal(DATA), card: [usage[3], usage[4], usage[5], usage[6], usage[7]], calendar: cal[3],
    detail: crDetail(usage), calendarDetail: crDetail(cal) }; })()`);
const planData = { tickets: [], prs: [], working_now: [], settings: {}, generated_at: new Date().toISOString() };
const planDollars = { budget_week: 400, since_reset: 272, rolling_7d: 300, today: 12, last_5h: 3, stop_at: 0.85, by_day: [{ day: "Mon 2", usd: 100 }, { day: "Tue 3", usd: 172 }] };
setData({ ...planData, spend: planDollars });
out.planNotChecked = planView();
setData({ ...planData, spend: { ...planDollars, plan_used: { percent: 45, checked: "Fri 6 Nov, 4:54pm" } } });
out.planMeasured = planView();
setData({ ...planData, spend: { ...planDollars, plan_used: { percent: "<b>45", checked: bad } } });
out.planBad = planView();
setData({ ...planData, spend: { ...planDollars, plan_used: { percent: 45, checked: bad } } });
out.planBadChecked = planView();
setData({ tickets: [ticket(1), ticket(2)], prs: [{ number: 3, state: "Waiting for review" }], working_now: [{ role: "QA tester" }],
  merged_today: [{ number: 4 }], robots_running: 5, runners: { online: 2, total: 4, names: ["DILSHAN-2", "PRIVATE"] }, settings: {}, spend: { budget_week: 100, since_reset: 25, today: 1.5 } });

// CARDS and INBOX extras (#1183, #1185): hq-extra.json from scripts/hq_data.py
const fresh = new Date(Date.now() - 5 * 60000).toISOString();
const extra = {
  updated_at: fresh, inbox_error: null,
  inbox: [{ number: 12, title: "Pick the storyboard", group: "APPROVE LOOKS", updated_at: fresh },
    { number: 11, title: bad, group: "DECIDE", updated_at: fresh }, { number: 10, title: "Odd group", group: bad },
    { number: 9, title: "Sign-up form", group: "PRESS SUBMIT" }, { number: 8, title: "Later", group: "DISCUSS LATER" },
    { number: "x", title: "no number" }],
  cards: {
    earnings: { usd: 0, measured: true, tracks: 3, track_names: ["Freelance worker", bad] },
    videos: { stats_connected: false, per_week: 6, published: null, channels: [{ name: "Revo", days: ["Mon", "Thu"] }, { name: bad, days: [bad] }],
      next: { channel: "Nova", day: "Tue", at: new Date(Date.now() + 3600e3).toISOString() } },
    calendar: { today: "Mon 2 Nov", posts_today: ["Revo"], next_post: { channel: "Nova", day: "Tue", at: new Date(Date.now() + (19 * 60 + 36) * 60000 + 20000).toISOString() },
      usage: { day: 1, line_pct: 13, line: [13, 26, 39, 52, 65, 81, 99], ends: "Tue 10 am" } },
    reports: { count: 6, latest: { date: "2026-10-29", name: "arvex report", path: "dilshans-requests/daily-reports/2026-10-29-arvex-report.html" } },
    accounts: { platforms: [{ name: "Fiverr", status: "LIVE" }, { name: "Etsy", status: "IN PLAN" }, { name: bad, status: bad }], count: 3, live: 1 },
  },
};
ctx.__x = extra;
setData({ tickets: [ticket(1)], prs: [], working_now: [], repo: "arvex/ARVEX", settings: { web: "https://gitea.example.ts.net" },
  spend: { budget_week: 100, since_reset: 9 }, generated_at: fresh });
out.extraCards = ev("cardMods(DATA, __x).map(m => [m[0], m[9], m[2], m[4], m[5]])");
out.extraText = ev("Object.fromEntries(cardMods(DATA, __x).map(m => [m[0], m[3]]))");
out.extraLinks = ev("cardMods(DATA, __x).map(m => m[10]).filter(Boolean)");
out.extraHtml = ev("cardMods(DATA, __x).map(cardHTML).join('')");
out.extraNoOffice = ev("(() => { const d = DATA; DATA = null; const r = cardMods(null, __x).map(m => m[9]); DATA = d; return r; })()");
out.extraEmpty = ev("cardMods(DATA, { cards: {} }).map(m => m[9])");
out.inbox = ev("todoView(__x, { g9: true })");
out.inboxGroups = ev("(inboxRows(__x) || []).map(r => [r.k, r.group])");
out.inboxNoData = ev("(() => { const d = DATA; DATA = null; const r = todoView(__x, {}).html; DATA = d; return r; })()");
out.inboxExample = ev("todoView(null, {})");
out.inboxDown = ev("todoView({ cards: {}, inbox: null, inbox_error: 'URLError' }, {})");
out.inboxLastSeen = ev(`todoView({ cards: {}, inbox: [{ number: 5, title: "Old one", group: "DECIDE" }], inbox_error: "OSError",
  inbox_last_ok: new Date(Date.now() - 30 * 60000).toISOString(), updated_at: new Date().toISOString() }, {})`);
out.prune = ev(`(() => {
  const pr = (x, td) => { const changed = pruneTicks(x, td); return [changed, td]; };
  return {
    real: pr(__x, { g9: true, g99: true, g8: false, i1: true, other: true }),  // g99 and g8: g8 is in the list, g99 is not
    down: pr({ cards: {}, inbox: __x.inbox, inbox_error: "OSError" }, { g99: true }),
    never: pr({ cards: {}, inbox: null, inbox_error: "OSError" }, { g99: true }),
    none: pr(null, { g99: true }),
    empty: pr({ cards: {}, inbox: [] }, { g99: true, i0: true }),
  };
})()`);
out.inboxEmpty = ev("todoView({ cards: {}, inbox: [], updated_at: new Date().toISOString() }, {})");
// answered_waiting (#1484): answered tickets get their own heading and never count as waiting
out.inboxAnswered = ev(`todoView({ cards: {}, updated_at: new Date().toISOString(),
  inbox: [{ number: 7, title: "Still open", group: "DECIDE" }],
  answered_waiting: [{ number: 6, title: "<img src=x onerror=alert(1)>", answered_at: new Date(Date.now() - 90 * 60000).toISOString() }, { number: "x", title: "no number" }] }, {})`);
out.inboxAnsweredOnly = ev(`todoView({ cards: {}, updated_at: new Date().toISOString(), inbox: [],
  answered_waiting: [{ number: 6, title: "Engine video", answered_at: null }] }, {})`);
out.inboxAnsweredExample = ev("todoView({ cards: {}, inbox: null, answered_waiting: [{ number: 6, title: 'x' }] }, {})");

// EARN on hq-extra.json (#1125): real tracks, platforms and inbox rows; v13's examples only without the file
ctx.__xe = { ...extra, cards: { ...extra.cards, earnings: { usd: 12.5, measured: false, tracks: 3,
  track_names: ["Freelance worker", "<script>alert(1)</script>", 7] } } };
out.earnReal = ev("earnHTML(DATA, __xe, { g9: true })");
out.earnMeasured = ev("earnHTML(DATA, { ...__xe, cards: { ...__xe.cards, earnings: { usd: 40, measured: true, track_names: [] } } }, {})");
out.earnOdd = ev("earnHTML(DATA, { cards: { earnings: { usd: 'x', measured: 'yes', track_names: 'no' }, accounts: { platforms: [null, { name: 3 }] } } }, {})");
out.earnOld = ev(`earnHTML(DATA, { ...__xe, updated_at: new Date(Date.now() - 181 * 60000).toISOString() }, {})`);
out.earnMissing = ev("earnHTML(DATA, null, {})");
out.earnNoData = ev("earnHTML(null)");
out.earnGiteaDown = ev("earnHTML(DATA, { ...__xe, inbox_error: 'OSError' }, {})");
out.earnMs = ev("(() => { const t = Date.now(); for (let i = 0; i < 20; i++) earnHTML(DATA, __xe, {}); return (Date.now() - t) / 20; })()");
// EARN's big goals (#1125): every epic, earning tracks first, odd entries skipped, names escaped
ctx.__goals = [{ title: "ARVEX stability", done: 4, total: 7, eta: "Sun 8 Nov" }, null, "x",
  { title: "Shorts", done: 9, total: 13, earning: true }, { title: "<img src=x onerror=alert(1)>", done: 1, total: 2 },
  { title: "Shop", done: 0, total: 0, track: "shop" }];
out.earnGoals = ev("earnHTML({ ...DATA, epics: __goals }, __xe, {})");
out.earnNoGoals = ev("[earnHTML({ ...DATA, epics: [] }, __xe, {}), earnHTML({ ...DATA, epics: 'no' }, __xe, {})]");
// CHARTS' usage links (#1125): only the two claude.ai pages /office/ had become links, never another claude.ai address
out.usageLinks = ev(`[usageReal(DATA), usageExample(), lnk("https://claude.ai/artifact/other", "x"), lnk("http://claude.ai/settings/usage", "x")]`);

// CARDS ring (#1194): a fake page with event listeners, a fake clock and rAF; drag, click, keys and the details panel
function cardsRun(data, x, reduced) {
  const els = {}, winL = {};
  let doc = null;
  const mk = (id, extra = {}) => ({
    id, tagName: "DIV", className: "", dataset: {}, hidden: false, scrollTop: 0, offsetWidth: 0, parent: null, L: {}, _html: "", face: null,
    style: { display: "", setProperty(k, v) { this[k] = v; } },
    classList: { s: new Set(), toggle(c, on) { on ? this.s.add(c) : this.s.delete(c); }, add(c) { this.s.add(c); }, remove(c) { this.s.delete(c); }, contains(c) { return this.s.has(c); } },
    addEventListener(t, f) { (this.L[t] = this.L[t] || []).push(f); },
    appendChild(c) { c.parent = this; }, setAttribute() {}, focus() { doc.activeElement = this; },
    closest(sel) { for (let n = this; n; n = n.parent) { if (sel === ".cr-card" && /\bcr-card\b/.test(n.className)) return n; if (sel === "a" && n.tagName === "A") return n; } return null; },
    querySelector(sel) { return sel === ".cr-face" ? this.face : null; }, querySelectorAll: () => [],
    get innerHTML() { return this._html; },
    set innerHTML(h) { this._html = h; this.face = /cr-face/.test(h) ? mk(id + "-face", { parent: this }) : null; },
    textContent: "", getContext: () => new Proxy({}, { get: () => () => ({ addColorStop() {} }) }), width: 0, height: 0,
    ...extra });
  const el = (id) => els[id] || (els[id] = mk(id));
  let clock = 1000, rafs = [];
  doc = { getElementById: el, createElement: () => mk("card"), querySelector: () => el("tab-button"), activeElement: null, body: el("body") };
  const m = vm.createContext({ HQ_NO_START: true, console, Date, URL, Number, Math, Set, Map, Object, Array, String, JSON, Promise, RegExp,
    performance: { now: () => clock }, document: doc, innerWidth: 1920, innerHeight: 1080, devicePixelRatio: 1,
    matchMedia: () => ({ matches: !!reduced }), addEventListener(t, f) { (winL[t] = winL[t] || []).push(f); },
    requestAnimationFrame: (f) => { rafs.push(f); return rafs.length; }, cancelAnimationFrame: () => { rafs = []; } });
  m.globalThis = m;
  loadHq(m);
  const v = (c) => vm.runInContext(c, m);
  const run = (ms) => { const end = clock + ms; while (clock < end) { clock += 16.7; const q = rafs; rafs = []; q.forEach((f) => f(clock)); } };
  const fire = (node, type, ev) => (node.L[type] || []).forEach((f) => f({ preventDefault() {}, currentTarget: node, timeStamp: clock, type, ...ev }));
  const key = (k) => (winL.keydown || []).forEach((f) => f({ key: k, preventDefault() {}, target: doc.body }));
  const r = { errors: [] };
  try {
    m.__d = data; m.__x = x;
    v("DATA = __d; EXTRA = __x; failed = false; crInit(); renderCards();");
    el("v-cards").style.display = "block";
    const stage = el("cr-stage"), ring = el("cr-ring"), card = (i) => v("crCards[" + i + "]"), filt = (i) => card(i).face.style.filter;
    r.handlers = { stage: Object.keys(stage.L).sort(), ring: Object.keys(ring.L), keys: (winL.keydown || []).length,
      buttons: ["cr-prev", "cr-next", "cr-rp", "cr-x", "cr-scrim"].filter((id) => typeof el(id).onclick === "function") };
    v("crStart()"); run(reduced ? 50 : 7000);
    r.frontAfterIntro = v("crFront()");
    r.loopStopped = rafs.length === 0 && v("crMode") === "rest";
    r.frontFilter = filt(r.frontAfterIntro);
    r.frontSel = card(r.frontAfterIntro).classList.contains("sel");
    r.sideBlur = [1, 3, 4, 5].map((i) => { const f = /blur\(([\d.]+)px\)/.exec(filt(i) || ""); return f ? +f[1] : 0; });
    // a slow mouse drag 200 px to the left brings the right-hand card to the front
    fire(stage, "pointerdown", { pointerId: 1, clientX: 900, clientY: 500, button: 0, pointerType: "mouse" });
    [880, 820, 760, 700].forEach((cx) => { clock += 30; fire(stage, "pointermove", { pointerId: 1, clientX: cx, clientY: 505 }); });
    run(50);
    r.blurWhileDragging = /blur/.test(filt(r.frontAfterIntro));
    clock += 300; fire(stage, "pointerup", { pointerId: 1, clientX: 700, clientY: 505 });
    fire(ring, "click", { target: card(1).face }); // the click that ends a drag opens nothing
    run(reduced ? 50 : 1500);
    r.frontAfterDrag = v("crFront()");
    r.panelAfterDrag = v("crPanel");
    // a fast flick goes further (momentum), but at most 4 cards
    fire(stage, "pointerdown", { pointerId: 2, clientX: 900, clientY: 500, button: 0, pointerType: "touch" });
    [880, 800, 700].forEach((cx) => { clock += 16; fire(stage, "pointermove", { pointerId: 2, clientX: cx, clientY: 500 }); });
    clock += 16; fire(stage, "pointerup", { pointerId: 2, clientX: 700, clientY: 500 });
    fire(ring, "click", { target: card(0).face });
    run(1500);
    r.frontAfterFlick = v("crFront()");
    // an up/down swipe leaves the ring alone (the page scrolls)
    const before = v("crFront()");
    fire(stage, "pointerdown", { pointerId: 3, clientX: 500, clientY: 300, button: 0, pointerType: "touch" });
    fire(stage, "pointermove", { pointerId: 3, clientX: 504, clientY: 380 });
    fire(stage, "pointermove", { pointerId: 3, clientX: 520, clientY: 460 });
    fire(stage, "pointerup", { pointerId: 3, clientX: 520, clientY: 460 });
    run(800);
    r.verticalKeepsFront = v("crFront()") === before && v("crMode") === "rest";
    // keys and buttons step one card
    key("ArrowRight"); run(1200); r.afterRight = v("crFront()");
    key("ArrowLeft"); run(1200); r.afterLeft = v("crFront()");
    el("cr-prev").onclick(); run(1200); r.afterPrev = v("crFront()");
    el("cr-next").onclick(); run(1200); r.afterNext = v("crFront()");
    // reduced motion: one frame and the step is done
    key("ArrowRight"); run(20); r.stepDoneInOneFrame = v("crMode") === "rest" && v("crFront()") === (r.afterNext + 8) % 9;
    run(1200);
    // click a side card: it flicks to the front; click it again: the details panel opens
    const start = v("crFront()"), side = (start + 2) % 9;
    fire(ring, "click", { target: card(side).face });
    r.panelAfterSideClick = v("crPanel");
    run(1500);
    r.frontAfterSideClick = v("crFront()") === side;
    fire(ring, "click", { target: card(side).face });
    r.panelOpen = v("crPanel") === side && el("cr-scrim").hidden === false;
    r.panelHtml = el("cr-pc").innerHTML;
    r.focusOnOpen = doc.activeElement === el("cr-x");
    key("ArrowRight"); run(1200); r.keysIgnoredWhileOpen = v("crFront()") === side;
    key("Escape"); r.escCloses = v("crPanel") === -1 && el("cr-scrim").hidden === true;
    key("Enter"); r.enterOpens = v("crPanel") === side; el("cr-x").onclick(); r.xCloses = v("crPanel") === -1;
    key("Enter"); el("cr-scrim").onclick({ target: el("cr-panel") }); r.insideClickKeeps = v("crPanel") === side;
    el("cr-scrim").onclick({ target: el("cr-scrim") }); r.outsideCloses = v("crPanel") === -1;
    r.panels = v("MODS.map((m, i) => crPanelHTML(i))");
    key("Enter"); v("crStop()"); r.leavingTheTabCloses = v("crPanel") === -1;
  } catch (e) { r.errors.push(String(e && e.stack || e)); }
  return r;
}
const xBad = JSON.parse(JSON.stringify(extra));
xBad.cards.reports.recent = [{ date: bad, name: bad, path: "dilshans-requests/daily-reports/x.html" }, { date: "2026-10-28", name: "ok", path: "../../etc/passwd" }];
xBad.cards.accounts.source = bad;
xBad.cards.calendar.week = { Mon: ["Revo", bad], [bad]: [] };
out.cardsUi = cardsRun(hostile, xBad, false);
out.cardsUiReduced = cardsRun(null, null, true);
// #1192: "working" needs a running job, so one runs here (the hostile row's odd status only waits)
out.cardsUiReal = cardsRun({ ...hostile, working_now: [...hostile.working_now, { role: "Backend developer", ref: 21, status: "in_progress", workflow: "Office pipeline" }], tickets: [ticket(21, { stage: "Working now", priority: true, title: "Fix the ring" }), ticket(22, { stage: "In review" }), ticket(23)],
  repo: "arvex/ARVEX", settings: { web: "https://gitea.example.ts.net" } }, extra, false).panels;

// MAP (#1180): draw 200 frames on a fake canvas, with real office data, and count bad numbers or errors
function mapRun(W, H, data, extra) {
  const bad = [], texts = [];
  let calls = 0;
  const grad = { addColorStop: (o, c) => { if (!(o >= 0 && o <= 1) || /NaN|undefined/.test(c)) bad.push("stop " + o + " " + c); } };
  const ctx2d = () => new Proxy({}, {
    get: (t, k) => {
      if (k in t) return t[k];
      if (k === "measureText") return (s) => ({ width: String(s).length * 6 });
      if (k === "createRadialGradient" || k === "createLinearGradient") return (...a) => { a.forEach((v) => { if (!Number.isFinite(v)) bad.push(k + " " + a); }); return grad; };
      if (k === "fillText") return (...a) => { calls++; texts.push(String(a[0])); };
      return (...a) => { calls++; a.forEach((v) => { if (typeof v === "number" && !Number.isFinite(v)) bad.push(k + " " + a); }); };
    },
    set: (t, k, v) => { if (typeof v === "string" && /NaN|undefined/.test(v)) bad.push(k + "=" + v); t[k] = v; return true; },
  });
  const els = {};
  const el = (id) => els[id] || (els[id] = {
    id, style: { display: "", setProperty(k, v) { if (/NaN|undefined/.test(v)) bad.push(k + ":" + v); this[k] = v; } },
    classList: { s: new Set(), toggle(c, on) { on ? this.s.add(c) : this.s.delete(c); }, add(c) { this.s.add(c); }, remove(c) { this.s.delete(c); }, contains(c) { return this.s.has(c); } },
    addEventListener() {}, setAttribute() {}, focus() {}, querySelectorAll: () => [], innerHTML: "", textContent: "", offsetWidth: 0,
    getContext: () => ctx2d(), width: 0, height: 0,
  });
  let rafs = 0;
  const m = vm.createContext({ HQ_NO_START: true, console, Date, URL, Number, Math, Set, Map, Object, Array, String, JSON, Promise, performance,
    document: { getElementById: el, createElement: () => el("rf" + Math.random()), activeElement: null, body: el("body") },
    innerWidth: W, innerHeight: H, devicePixelRatio: 1, matchMedia: () => ({ matches: false }), addEventListener() {},
    requestAnimationFrame: () => ++rafs });
  m.globalThis = m;
  loadHq(m);
  m.__data = data;
  m.__extra = extra || null;
  const r = { errors: [] };
  try {
    vm.runInContext("DATA = __data; failed = false; LIT = working(); OFF = offGroups(__extra); mapInit(); mapStates(); mapHud(); size();", m);
    for (let i = 0; i < 200; i++) {
      if (i === 100) vm.runInContext("setFocus(0)", m);
      vm.runInContext("frame(" + (1000 + i * 16.7) + ")", m);
    }
  } catch (e) { r.errors.push(String(e && e.stack || e)); }
  const v = (c) => vm.runInContext(c, m);
  r.bad = bad.slice(0, 5);
  r.badCount = bad.length;
  r.calls = calls;
  r.rafs = rafs;
  r.kx = v("hubs.kx");
  r.spread = v("Math.round(Math.max(...hubs.map(h => h.x)) - Math.min(...hubs.map(h => h.x)))");
  r.zoom = v("Math.round(zoom * 100) / 100");
  r.states = v("Object.fromEntries(DEPTS.flatMap(d => d.jobs).filter(j => j.st !== 'd').map(j => [j.role, j.st]))");
  r.counts = v("ALL");
  r.off = v("Object.fromEntries(DEPTS.filter(d => d.off).map(d => [d.n, d.off]))");
  r.hud = el("mp-hud").innerHTML;
  r.core = el("mp-core").textContent;
  r.view = el("mp-view").textContent;
  r.panel = v("jobHTML(DEPTS[1].jobs[0])");
  r.brain = v("brainHTML()");
  r.panelQueued = v("jobHTML(DEPTS[1].jobs.find(j => j.role === 'code-reviewer'))");
  r.deptCounts = v("Object.fromEntries(DEPTS.map(d => [d.n, [d.cnt.w, d.cnt.q]]))");
  // OFF tag (#1197): drawn zoomed out with no hover; the explanation only on hover
  texts.length = 0;
  v("setFocus(-1, true); hover = null; frame(5000)");
  r.offTags = texts.filter((t) => t === "OFF").length;
  r.offHelp = texts.filter((t) => /turned off on Gitea/.test(t)).length;
  texts.length = 0;
  v("hover = { hub: hubs.find(h => h.d.n === 'OPERATIONS') }; frame(5100)");
  r.offHelpHover = texts.filter((t) => /turned off on Gitea: Dilshan turns it on/.test(t)).length;
  r.offFiles = texts.filter((t) => /\.yml/.test(t));
  return r;
}
// MAP deep dive (#1193): a fake page with listeners; particles, the drawer, the worker panel and the back steps
function mapDeep(W, H, data, reduced) {
  const winL = {};
  const ctx2d = () => new Proxy({}, { get: (t, k) => (k in t ? t[k] : k === "measureText" ? (s) => ({ width: String(s).length * 6 })
    : k === "createRadialGradient" || k === "createLinearGradient" ? () => ({ addColorStop() {} }) : () => {}), set: (t, k, v) => { t[k] = v; return true; } });
  const els = {};
  const el = (id) => els[id] || (els[id] = {
    id, L: {}, style: { display: "", setProperty(k, v) { this[k] = v; } }, dataset: {},
    classList: { s: new Set(), toggle(c, on) { (on === undefined ? !this.s.has(c) : on) ? this.s.add(c) : this.s.delete(c); }, add(c) { this.s.add(c); }, remove(c) { this.s.delete(c); }, contains(c) { return this.s.has(c); } },
    addEventListener(t, f) { (this.L[t] = this.L[t] || []).push(f); }, setAttribute(k, v) { this[k] = v; }, focus() {}, querySelectorAll: () => [],
    innerHTML: "", textContent: "", offsetWidth: 120, offsetHeight: 30, scrollTop: 0, getContext: () => ctx2d(), width: 0, height: 0 });
  let clock = 1000;
  const m = vm.createContext({ HQ_NO_START: true, console, Date, URL, Number, Math, Set, Map, Object, Array, String, JSON, Promise, RegExp, encodeURIComponent,
    performance: { now: () => clock }, document: { getElementById: el, createElement: () => el("rf" + Math.random()), activeElement: null, body: el("body") },
    innerWidth: W, innerHeight: H, devicePixelRatio: 1, matchMedia: () => ({ matches: !!reduced }),
    addEventListener(t, f) { (winL[t] = winL[t] || []).push(f); }, requestAnimationFrame: () => 1 });
  m.globalThis = m;
  loadHq(m);
  const v = (c) => vm.runInContext(c, m);
  const frames = (n) => { for (let i = 0; i < n; i++) { clock += 16.7; v("frame(" + clock + ")"); } };
  const key = (k) => (winL.keydown || []).forEach((f) => f({ key: k, target: el("body") }));
  const state = () => v("[panelOpen, drawerOpen, focus]");
  const r = { errors: [] };
  m.__data = data;
  try {
    v("DATA = __data; failed = false; LIT = working(); mapInit(); mapStates(); mapHud(); size();");
    el("cv").style.display = "block";
    frames(60);
    r.expected = v("MAPW.expected");
    r.placed = v("MAPW.placed");
    r.onOrbs = v("DEPTS.reduce((a, d) => a + d.jobs.reduce((b, j) => b + j.work.length, 0), 0)");
    r.particles = v("PICK.length");
    r.particleKeys = v("PICK.map(p => p.it.k).sort((a, b) => a - b).join(',') === MAPW.list.map(x => x.k).join(',')");
    const drawers = v("DEPTS.map((d, i) => drawerHTML(i))");
    r.drawerRows = drawers.map((h) => (h.match(/class="mw"/g) || []).length);
    const keys = drawers.flatMap((h) => [...h.matchAll(/class="mw"[^>]*data-k="(\d+)"/g)].map((x) => Number(x[1])));
    r.drawerKeysOnce = keys.length === new Set(keys).size && keys.length === r.expected;
    r.drawerOrder = drawers.map((h) => [...h.matchAll(/class="mw"[^>]*data-k="(\d+)"/g)].map((x) => v("(it => [it.st, String(it.w.ref)])(MAPW.list[" + x[1] + "])")));
    r.byDept = v("Object.fromEntries(DEPTS.map(d => [d.n, d.jobs.reduce((b, j) => b + j.work.length, 0)]))");
    r.unmatched = v("MAPW.list.filter(x => x.fb).map(x => [x.w.role, x.orb])");
    r.workers = v("MAPW.list.map(x => [x.w.role, x.orb, x.st, x.model, x.mins])");
    r.panels = v("MAPW.list.map(workerHTML)");
    // hover a particle: the tooltip names the worker (escaped)
    const p0 = v("(p => ({ x: p.x, y: p.y, k: p.it.k }))(PICK.find(p => p.it.st === 'w') || PICK[0])");
    (el("cv").L.pointermove || []).forEach((f) => f({ pointerType: "mouse", clientX: p0.x, clientY: p0.y }));
    r.tip = el("mp-tip").innerHTML;
    r.tipOn = el("mp-tip").classList.contains("on");
    // click that particle: the group flies in with its drawer, and the worker's panel opens out of the particle
    el("cv").onclick({ clientX: p0.x, clientY: p0.y });
    r.steps = [state()];
    r.panelWorker = el("pc").innerHTML;
    r.origin = [el("panel").style["--ox"], el("panel").style["--oy"]];
    r.clickedDept = v("MAPW.list[" + p0.k + "].dept");
    r.focusDept = v("focus >= 0 ? DEPTS[focus].n : null");
    r.back = el("mp-back").textContent;
    frames(80);
    r.zoomWithDrawer = v("Math.round(zoom * 100) / 100");
    key("Escape"); r.steps.push(state()); r.backAfterOne = el("mp-back").textContent;
    key("Escape"); r.steps.push(state());
    frames(80); r.zoomBack = v("Math.round(zoom * 100) / 100");
    key("Escape"); r.steps.push(state());
    // a row in the drawer opens its worker; a click on the ticket link inside the row doesn't
    v("openGroup(1)"); frames(10);
    const row = (k, inLink) => ({ type: "click", target: { closest: (s) => (s === "a" ? (inLink ? {} : null) : s === ".mw" ? { dataset: { k: String(k) }, classList: { add() {}, remove() {} }, closest: (q) => (q === "#mp-dc" ? {} : null) } : null) } });
    const k1 = v("MAPW.list.find(x => x.dept === 'QUALITY').k");
    v("mwOpen")(row(k1, true)); r.linkClickKeepsPanelShut = !v("panelOpen");
    v("mwOpen")(row(k1, false)); r.rowOpens = v("panelOpen") && el("pc").innerHTML === v("workerHTML(MAPW.list[" + k1 + "])");
    v("mwHover")({ target: row(k1).target }); r.hoverRing = v("hiRole === MAPW.list[" + k1 + "].job");
    // back button and empty space step back the same way
    el("mp-back").onclick(); r.backBtn = state();
    el("cv").onclick({ clientX: 3, clientY: H - 3 }); r.emptyClick = state();
    v("openGroup(0)"); el("mp-dx").onclick(); r.drawerX = state();
    v("openGroup(2)"); frames(1); r.afterOneFrame = v("[Math.round(zoom * 100) / 100, tw === null, hubs[2].exW, exP(hubs[2], 0, 1)]");
    // #1216: a hand swipe lights group 1, then a resize rebuilds `hubs`; the light must move to the new hub object
    v("goBack(); goBack(); HQ_MAP.step(1); HQ_MAP.step(1)");
    const lit = () => v("hover && hover.hub ? [hubs.includes(hover.hub), hover.hub.i] : null");
    r.handLit = lit();
    m.innerWidth = W - 120; (winL.resize || []).forEach((f) => f());
    r.handLitAfterResize = lit();
    v("HQ_MAP.step(1)"); r.handStepAfterResize = lit();
  } catch (e) { r.errors.push(String(e && e.stack || e)); }
  return r;
}
// working and waiting as every tab shows them, from one data.json (#1192)
function allTabs(data) {
  setData(data);
  const n = (re, s) => { const m = re.exec(s); return m ? Number(m[1]) : null; };
  const live = ev('liveReal(DATA, "All")'), team = ev("teamHTML(DATA)"), m = mapRun(1280, 800, data);
  const office = ev("cardMods(DATA).find(c => c[0] === 'OFFICE')");
  const teamNow = [...team.matchAll(/Now: (\d+) working, (\d+) waiting/g)].map((x) => [Number(x[1]), Number(x[2])]);
  const sumText = ev("sumHTML(DATA)"), brain = m.brain;
  const est = (s) => (s.match(/>ESTIMATE</g) || []).length;
  return {
    counts: ev("officeCounts(DATA)"),
    live: { working: n(/<b>(\d+)<\/b><span>WORKING NOW/, live), waiting: n(/<b>(\d+)<\/b><span>WAITING/, live),
      who: (/id="live-who">([^<]*)</.exec(live) || [])[1] || null },
    map: { working: n(/● (\d+) WORKING/, m.hud), waiting: n(/● (\d+) WAITING/, m.hud), groups: m.deptCounts, errors: m.errors,
      brain: [n(/<i>WORKING<\/i>(\d+)/, brain), n(/<i>WAITING<\/i>(\d+)/, brain)] },
    team: { working: n(/Office now: (\d+) working/, team), waiting: n(/Office now: \d+ working, (\d+) waiting/, team), groups: teamNow },
    cards: { working: n(/(\d+) working, \d+ waiting/, office[3]), waiting: n(/\d+ working, (\d+) waiting/, office[3]), value: office[5] },
    sum: ev("Object.fromEntries(Object.entries(sumCounts(DATA)).map(([g, c]) => [g, [c.w, c.q]]))"),
    sumLine: [n(/(\d+) runs \(\d+ in progress\)/, sumText), n(/\d+ runs \((\d+) in progress\)/, sumText)],
    estimate: { live: est(live), hud: est(m.hud), brain: est(brain), team: est(team), sum: est(sumText), card: /\(estimate\)/.test(office[3]) },
    state: ev("officeState()"),
  };
}
// #1193 on one data.json: every unfinished row placed, as particles and as drawer rows, at both widths
function placedCounts(data) {
  const out = {};
  [[1920, 1080], [390, 844]].forEach(([w, h]) => {
    const d = mapDeep(w, h, data);
    out[w] = { expected: d.expected, placed: d.placed, onOrbs: d.onOrbs, particles: d.particles, drawerRows: d.drawerRows.reduce((a, b) => a + b, 0),
      byDept: d.byDept, unmatched: d.unmatched, bogusMinutesShownAsDash: d.panels.filter((p) => p.includes("TIME ON JOB</td><td>—")).length,
      steps: d.steps, errors: d.errors };
  });
  return out;
}
if (process.argv[3]) {
  const real = JSON.parse(fs.readFileSync(process.argv[3], "utf8"));
  console.log(JSON.stringify({ ...allTabs(real), placed: placedCounts(real) }));
  process.exit(0);
}

const mapData = {
  generated_at: new Date().toISOString(), settings: {}, prs: [],
  tickets: [ticket(8, { stage: "Working now", working: ["Frontend developer"] }), ticket(9, { stage: "In review", working: ["Approver", "Developer"] }),
    ticket(10, { stage: "Waiting", title: bad })],
  working_now: [{ role: "QA tester", ref: 9, status: "in_progress", workflow: "Office pipeline" }, { role: "Code reviewer", ref: 10, status: "queued" }],
};
const offExtra = { cards: {}, off_workflows: [{ workflow: "office-coo.yml", group: "OPERATIONS" }, { workflow: "office-release.yml", group: "OPERATIONS" },
  { workflow: "office-ideas.yml", group: "GROWTH" }, { workflow: bad, group: "OPERATIONS" }, { workflow: "x.yml", group: "NOPE" }, null] };
out.map1920 = mapRun(1920, 1080, mapData, offExtra);
out.map390 = mapRun(390, 844, mapData, offExtra);
out.mapOld = mapRun(1280, 800, mapData, { cards: {} });
// a group with a working role shows no tag even with a timer off
out.mapBusy = mapRun(1280, 800, { ...mapData, working_now: [{ role: "Release manager", ref: 9, status: "in_progress", workflow: "x" }] }, offExtra);
out.mapExample = mapRun(1280, 800, null);

// #1193: the MAP deep dive. Unstarted jobs carry a huge "minutes"; one name no group knows; one hostile row.
const job = (role, ref, status, extra = {}) => ({ role, ref, status, run: 500 + ref, workflow: "Office pipeline", title: "Office #" + ref,
  url: "https://gitea.example.ts.net/arvex/ARVEX/actions/runs/" + (500 + ref) + "/jobs/1", group: "Checking", ...extra });
const deepData = {
  generated_at: new Date().toISOString(), repo: "arvex/ARVEX", settings: { web: "https://gitea.example.ts.net" }, prs: [],
  tickets: [ticket(30, { title: "Ticket thirty" })],
  working_now: [job("Reviewer", 31, "queued", { minutes: 29893303 }), job("Approver", 30, "requested", { minutes: 12 }),
    job("Developer (fix round)", 29, "in_progress", { minutes: 35 }), job("Code reviewer", 28, "in_progress", { minutes: 125 }),
    job("Mystery bot", 27, "pending"), { role: bad, ref: bad, run: bad, title: bad, workflow: bad, status: bad, url: "javascript:alert(1)", group: bad, minutes: bad },
    job("QA tester", 26, "completed", { minutes: 3 }), job("Re-checker", 25, "waiting", { minutes: "" }), job("Builder", 24, "running", { minutes: 10001 })],
};
out.deep1920 = mapDeep(1920, 1080, deepData);
out.deep390 = mapDeep(390, 844, deepData);
out.deepReduced = mapDeep(1280, 800, deepData, true);
out.deepExample = mapDeep(1280, 800, null);
out.deepPlacedReal = placedCounts(deepData);
// every office name ("Reviewer", "Triage"...) has an orb in the same group roleDept gives it
out.orbAliases = ev("Object.keys(ALIAS_GROUP).every(k => WORKER_ORB[k] && ROLE_GROUP[WORKER_ORB[k]] === ALIAS_GROUP[k])");
out.minutes = ev("[0, 35, 125, 10000, 10001, 29893303, null, undefined, '', 'x', -3, true].map(m => minText(jobMinutes({ minutes: m })))");

// #1187: WATCH, VIDEOS, TREE and SUMMARY from the PC's feed files, with and without them
const nowS = Date.now() / 1000;
const feed = (extra = {}) => ({
  beat: nowS - 30,
  health: { running: true, ram_free_gb: 0.6, ram_total_gb: 32, cpu: 91, vitals: [[nowS - 120, 20, 3.1, 1.5], [nowS - 60, 30, 3, 2], [nowS - 30, 91, 0.6, 5]] },
  metrics: { turns: [[nowS - 600, 0.6, 1.8, 2.4, false], [nowS - 300, null, 1.0, 1.5, true], [nowS - 100, 0.8, 3.0, 9.5, false]],
    heard: [[nowS - 500, 0.8], [nowS - 400, 0.6]], barge: [[nowS - 200, 0.1, 0.04, 0.01, 0.01]], mic_bg: [[nowS - 50, 0.0123]], echo: [],
    voice: [[nowS - 600, 2.4, 0.21, 0.06, 0.011, 0.83], [nowS - 100, 1.2, 0.34, 0.09, 0.0123, null], "bad"],
    tokens: [[nowS - 90, 16000, 300, 4], [nowS - 80, 17000, 0, 4]],
    count: { wakes: 3, sleeps: 2, starts: 1, typed: 1, spoken: 2, corrected: 1, no: 0 }, started_at: nowS - 3600, echo_on: false,
    echo_delay: null, phone: true, face: true, whisper: "small.en", threshold: 0.45, state: "Awake", states: [] },
  spend: { today: 0.12, month: 0.94, answers_today: 6, series: [[nowS - 500, 0.05], [nowS - 100, 0.12]], by_kind: [["chat · claude", 6, 0.12]] },
  events: [{ at: nowS - 200, kind: "WARNING", line: "2026-11-02 10:00:00,000 WARNING arvex.echo: Lost the PC's sound" },
    { at: nowS - 100, kind: "SELF CUT-OFF", line: "SELF CUT-OFF? barge" }],
  ...extra });
ctx.__feed = feed();
ctx.__tk = [{ n: 919, title: "Did you mean asks too often", at: "2026-10-28 12:51" }];
out.watchLoading = ev("feedTried = false; watchView(null, null, Date.now())");
out.watchMissing = ev("feedTried = true; watchView(null, null, Date.now())");
out.watchLive = ev("(() => { const d = DATA; DATA = null; const h = watchView(__feed, __tk, Date.now()); DATA = d; return h; })()");
out.bannerLive = ev("watchBanner(__feed, Date.now())");
ctx.__stale = feed({ beat: nowS - 6 * 60 });
out.bannerStale = ev("watchBanner(__stale, Date.now())");
out.bannerFresh5 = ev("watchBanner({ ...__stale, beat: Date.now() / 1000 - 5 * 60 }, Date.now()).html.includes('Feed stopped')");
ctx.__closed = feed({ health: { running: false, ram_free_gb: 8, ram_total_gb: 32, cpu: 10, vitals: [] } });
out.bannerClosed = ev("watchBanner(__closed, Date.now())");
out.watchEmpty = ev("watchView({ beat: Date.now() / 1000, health: {}, metrics: {}, spend: null, events: [] }, [], Date.now())");
ctx.__hostileFeed = feed({ metrics: { ...feed().metrics, whisper: bad, state: bad, voice: [[nowS - 9, bad, bad, bad, bad, bad], [nowS - 5, 1, bad, 0.1, 0.01, 0.9]] }, spend: { ...feed().spend, by_kind: [[bad, 1, 0.5]] },
  events: [{ at: nowS - 10, kind: bad, line: bad }] });
ctx.__hostileTk = [{ n: bad, title: bad, at: bad }];
out.watchHostile = ev("watchView(__hostileFeed, __hostileTk, Date.now()) + watchBanner(__hostileFeed, Date.now()).html");

// VIDEOS: Monday 2 Nov 2026 11:00 in Melbourne (AEDT, UTC+11), and a week that crosses the end of daylight saving
out.slots = ev(`[[[1, 4], ["11:00", "18:00"]], [[2, 5], ["11:00"]], [[3, 6], ["12:00"]], [[1, 4], ["xx"]]]
  .map(([d, t]) => { const ms = nextSlot(d, t, Date.UTC(2026, 10, 2, 0, 0)); return ms === null ? null : new Date(ms).toISOString(); })`);
out.slotsDst = ev(`[[[3, 6], ["12:00"]], [[1, 4], ["11:00"]]]
  .map(([d, t]) => new Date(nextSlot(d, t, Date.UTC(2027, 3, 3, 0, 0))).toISOString())`);
out.melText = ev("melText(Date.UTC(2026, 10, 2, 7, 0))");
const V = { generated_at: new Date().toISOString(), shorts_folder: true, uploads: 3,
  channels: [{ id: "revo", name: "Revo", slots: ["11:00", "18:00"], published: 2, scheduled: 1, next_publish: null, last_upload: "2026-11-01T01:00:00+00:00", views: 1143 },
    { id: "nova", name: "Nova", slots: ["13:00"], published: 0, scheduled: 0, next_publish: null, last_upload: null, views: null }],
  recent: [{ channel: "revo", publish_at: new Date(Date.now() - 864e5).toISOString() }, { channel: "revo", publish_at: new Date(Date.now() - 3600e3).toISOString() },
    { channel: "revo", publish_at: new Date(Date.now() + 864e5).toISOString() }],
  stats: null,
  latest: { folder: "2026-11-01-engine", channel: "revo", steps: { idea: { state: "done", note: bad }, script: { state: "done", note: "" },
    video: { state: "done", note: "" }, approve: { state: "waiting", note: "waiting for your review" }, youtube: { state: "todo", note: "" },
    instagram: { state: "untracked", note: "not tracked yet" }, pin: { state: "bogus", note: "" } } } };
ctx.__v = V;
out.videosNone = ev("feedTried = true; videosView(null, Date.now())");
out.videosLive = ev("videosView(__v, Date.now())");
out.videoChannels = ev("videoChannels(__v, Date.UTC(2026, 10, 2, 0, 0)).map(c => [c.id, c.published, c.times, c.next, c.views])");
out.videoChannelsNone = ev("videoChannels(null, Date.UTC(2026, 10, 2, 0, 0)).map(c => [c.id, c.published, c.times, c.next, c.views])");
ctx.__vh = { ...V, generated_at: bad, stats: { generated: bad, best: [{ title: bad, views: 5 }] }, channels: [{ id: "revo", slots: [bad], last_upload: bad, published: 1 }] };
out.videosHostile = ev("videosView(__vh, Date.now())");

// TREE
out.treeNone = ev("treeSteps(null).map(s => s.state)");
out.treeNoShort = ev("treeSteps({ channels: [], latest: null }).map(s => s.state)");
out.treeLive = ev("treeSteps(__v).map(s => s.state)");
out.treeTitles = ev("[treeTitle(null), treeTitle({ channels: [], latest: null }), treeTitle(__v)]");
out.treeKeys = ev("TREE_KEYS.length === PIPE.length");

// SUMMARY: per department from the office data's tickets and runs
setData({ generated_at: new Date().toISOString(), settings: {}, prs: [],
  tickets: [ticket(1, { stage: "Working now", working: ["Frontend developer", "Developer", "Reviewer"] }), ticket(2, { working: ["QA tester"] }), ticket(3)],
  working_now: [{ role: "QA tester", status: "in_progress" }, { role: "Code reviewer", status: "queued" }, { role: "Ideas scout", status: "queued" }, { role: bad }] });
out.sumCounts = ev("sumCounts(DATA)");
out.sumLive = ev("sumHTML(DATA)");
out.sumNone = ev("failed = false; sumHTML(null)");
out.sumOffline = ev("failed = true; const __s = sumHTML(null); failed = false; __s");

// one data.json mixing statuses, generic role names and "Working now" tickets (#1192)
const row = (role, status, ref = 20) => ({ role, status, ref, workflow: "Office pipeline", minutes: 3 });
const mixedData = {
  generated_at: new Date().toISOString(), settings: {}, prs: [], robots_running: 9, stages: { "Working now": 3 },
  tickets: [ticket(20, { stage: "Working now", working: ["Approver", "Code reviewer", "Developer (fix round)"] }),
    ticket(21, { stage: "Working now", working: ["Reviewer"] }), ticket(22, { stage: "Working now", working: ["Frontend developer"] })],
  working_now: [row("Reviewer", "in_progress"), row("QA tester", "in_progress"), row("Developer (fix round)", "in_progress"),
    row("Mystery bot", "in_progress"), row("Developer (fix round)", "queued"), row("Approver", "requested"), row("Code reviewer", "pending"),
    row("Security reviewer", "queued"), row("Re-checker", "waiting"), row("Mystery bot", "queued"), row("Product manager", "pending"),
    row("Builder", "completed"), row("Approver", "cancelled")],
};
out.mixed = allTabs(mixedData);
// #1438: job_counts, Gitea's own count as on JOBS, wins over the capped working_now rows for every tab's totals
out.dbCounts = allTabs({ ...mixedData, job_counts: { running: 16, waiting: 3, at: "2026-11-06T09:30:00Z" } });
out.dbIdle = allTabs({ ...mixedData, job_counts: { running: 0, waiting: 0, at: "2026-11-06T09:30:00Z" } });
out.dbBad = [null, {}, { running: "16", waiting: 3 }, { running: -1, waiting: 3 }, { running: 1.5, waiting: 3 }, { running: 16 }, "16"]
  .map((j) => (({ live, estimate }) => [live.working, live.waiting, estimate.live])(allTabs({ ...mixedData, job_counts: j })));

// #1196: a row with no status (or an empty one) is waiting by design, on every tab and on an orb
const noStatus = { generated_at: new Date().toISOString(), settings: {}, prs: [], tickets: [],
  working_now: [{ role: "QA tester", ref: 1, workflow: "Office pipeline" }, { role: "Code reviewer", ref: 2, status: "", workflow: "Office pipeline" }] };
out.runStateNoStatus = ev(`[{ role: "x" }, { role: "x", status: "" }, { role: "x", status: null }].map(runState)`);
out.noStatus = { ...allTabs(noStatus), sumText: ev("sumHTML(DATA)") };
out.noStatus.placed = (({ expected, placed, onOrbs, errors }) => ({ expected, placed, onOrbs, errors }))(mapDeep(1280, 800, noStatus));
// #1196: SUMMARY "runs" count only unfinished rows
setData({ generated_at: new Date().toISOString(), settings: {}, prs: [], tickets: [],
  working_now: [row("QA tester", "completed"), row("Code reviewer", "queued"), row("Approver", "in_progress")] });
out.sumRuns = { text: ev("sumHTML(DATA)"), counts: ev("sumCounts(DATA)") };
// #1196: a group lit only by ticket names says "on tickets"; one with jobs keeps "N working, M waiting"
const onTickets = { generated_at: new Date().toISOString(), settings: {}, prs: [],
  tickets: [ticket(40, { stage: "Working now", working: ["iOS developer", "Frontend developer"] })], working_now: [] };
setData(onTickets);
out.teamOnTickets = ev("teamHTML(DATA)");
out.teamOnTicketsNow = ev("teamNow(RG.findIndex(r => r[3].includes('ios-developer')))");
out.teamTicketsAndJob = ev("(() => { DATA.working_now = [{ role: 'iOS developer', status: 'queued' }]; return teamNow(RG.findIndex(r => r[3].includes('ios-developer'))); })()");
out.mapHudIdle = mapRun(1280, 800, mapData).hud;

// office data only (no hq-extra.json): the four office cards are live and say how old the data is; the five extra
// cards keep the example values, since the page no longer reads cards.json (#1446)
setData({ tickets: [ticket(1), ticket(2)], prs: [{ number: 3, state: "Waiting for review" }], working_now: [{ role: "QA tester" }],
  merged_today: [{ number: 4 }], robots_running: 5, runners: { online: 2, total: 4, names: ["DILSHAN-2", "PRIVATE"] }, settings: {}, spend: { budget_week: 100, since_reset: 25, today: 1.5 } });
ev("EXTRA = null; DATA.generated_at = new Date(Date.now() - 5 * 60e3).toISOString(); DATA.web = 'https://gitea.example.ts.net'");
out.officeCards = ev("cardMods(DATA).map(m => [m[0], m[9], m[3]])");
out.hudCount = ev("cardMods(DATA).filter(m => m[9] === true).length");

// LIVE catches up with the old /office/ page (#1446)
const liveTickets = [
  ...Array.from({ length: 20 }, (_, i) => ticket(100 + i)),
  ticket(200, { stage: "Failed" }), ticket(201, { stage: "Blocked" }), ticket(202, { overdue: true, eta_text: "Fri 6 Nov" }),
  ticket(203, { stage: "Blocked", overdue: true, eta_text: "Thu 5 Nov" }),
  ...Array.from({ length: 11 }, (_, i) => ticket(300 + i, { overdue: true, eta_text: "Mon 2 Nov" })),
];
// closed_by_day labels days "Wed 11"; the last one is today unless data.json was built before midnight
const dayLabel = (back) => { const d = new Date(); d.setDate(d.getDate() - back); return ["Sun", "Mon", "Tue", "Wed", "Thu", "Fri", "Sat"][d.getDay()] + " " + d.getDate(); };
const liveData = {
  generated_at: new Date().toISOString(), generated: "Wed 11 Nov, 5:00pm", repo: "arvex/ARVEX", settings: { web: "https://gitea.example.ts.net" },
  warnings: ["Cost scan stopped early"], stages: { Waiting: 98, Failed: 1, Blocked: 2 }, robots_running: 1,
  tickets: liveTickets,
  prs: Array.from({ length: 9 }, (_, i) => ({ number: 400 + i, title: "pr" + i, url: "", state: i ? "Waiting for review" : "Changes requested", age_hours: i })),
  working_now: Array.from({ length: 11 }, (_, i) => ({ role: "Developer", ref: 100 + i, status: i < 9 ? "in_progress" : "queued", minutes: i })),
  failures: Array.from({ length: 15 }, (_, i) => ({ title: "run" + i, workflows: ["office"], url: "", when: "today" })),
  merged_today: [{ number: 7, title: "m", url: "", when: "1pm" }], closed_by_day: [{ day: dayLabel(1), count: 4 }, { day: dayLabel(0), count: 6 }],
  jobs_by_hour: [{ hour: "9", Building: 2, Checking: 1, Planning: 3 }, { hour: "10", Building: 0, Checking: 0, Planning: 0 }],
  baseline: { when: "27 Oct, 10am to 12:40am", prs_merged: 84, tickets_done: 78, tickets_per_day: 100, per_day_when: "around 28 Oct" },
  spend: { today: 1.234, last_5h: 309.4, since_reset: 794.66, week_reset: "Mon 2 Nov", rolling_7d: 300, budget_week: 400, by_day: [], by_hour: [] },
};
setData(liveData);
out.live = ev(`({ closed: liveReal(DATA, "All"), open: liveReal(DATA, "All", { who: true, pr: true, fail: true, stuck: true }),
  usage: usageReal(DATA), poll: TOKENS.pollMs, extraPoll: TOKENS.extraPollMs,
  next: [nextText(120000, false), nextText(100000, false), nextText(59001, false), nextText(-5, false), nextText(50000, true)] })`);
setData({ ...liveData, warnings: [], baseline: undefined, failures: [], tickets: [ticket(1)], spend: {} });
out.liveQuiet = ev(`({ live: liveReal(DATA, "All"), usage: usageReal(DATA) })`);
setData({ ...liveData, closed_by_day: [{ day: dayLabel(2), count: 4 }, { day: dayLabel(1), count: 6 }], spend: { ...liveData.spend, rolling_7d: null } });
out.liveStale = { live: ev(`liveReal(DATA, "All")`), yesterday: dayLabel(1) };
out.teamHostile = ev(`teamHTML({ settings: {}, runners: { online: 1, total: 1, names: ["<img src=x onerror=alert(1)>"] } })`);
out.milestonesReal = ev('milestonesHTML({ milestones: [{ title: "v0.1.0", open: 76, closed: 116, due: "Wed 4 Nov" }] }, "")');
out.milestonesExample = ev('milestonesHTML({}, "")');
ev('DATA = { tickets: [{ number: 5, title: "Old bug", kind: "Bug" }, { number: 9, title: "New bug", kind: "Bug" }, { number: 12, title: "A feature", kind: "Feature" }] }');
out.watchBugs = ev("watchView(__feed, __tk, Date.now())");
out.watchOldList = ev("(() => { const d = DATA; DATA = null; try { return watchView(__feed, __tk, Date.now()) } finally { DATA = d } })()");
// USAGE (#1168): the day and the line around 10 am Melbourne (AEDT, UTC+11 in November), the drift light, missing pools
out.usageDays = ev(`["2026-11-01T22:59:00Z", "2026-11-01T23:00:00Z", "2026-11-02T22:59:00Z", "2026-11-02T23:00:00Z",
  "2026-11-06T23:30:00Z", "2026-11-08T08:00:00Z"].map(t => { const d = usageDay(Date.parse(t)); return [d.day, d.line, d.endsName]; })`);
out.usageEnds = ev(`melTime(usageDay(Date.parse("2026-11-04T01:00:00Z")).endsMs)`);
out.usageDrift = ev(`[[40, 40], [43, 40], [43.1, 40], [46, 40], [46.1, 40], [30, 40], [39, 40.1]].map(([p, l]) => { const d = usageDrift(p, l, null, null); return [d.level, d.gap]; })`);
out.usageForecast = ev(`[[Date.parse("2026-11-05T00:00:00Z"), Date.parse("2026-11-08T00:00:00Z")], [Date.parse("2026-11-09T00:00:00Z"), Date.parse("2026-11-08T00:00:00Z")],
  [null, Date.parse("2026-11-08T00:00:00Z")], [Date.parse("2026-11-05T00:00:00Z"), null], [Date.parse("2026-11-03T00:00:00Z"), Date.parse("2026-11-08T00:00:00Z")]]
  .map(([f, r]) => usageDrift(40, 40, f, r, Date.parse("2026-11-04T00:00:00Z")).level)`);
out.usageTokens = ev("TOKENS");
out.usageNoReading = ev("usageDrift(NaN, 40, null, null)");
const nowMs = Date.parse("2026-11-05T02:00:00Z");  // Thu 5 Nov, 1 pm Melbourne: day 4, line 52
const pool = (over = {}) => ({ pct: 50, source: "screenshot", read_at: "2026-11-04T23:00:00Z", reset_at: "2026-11-08T23:00:00Z", forecast_at: null, ...over });
ctx.__u = { pools: { all: pool({ pct: 55.4 }), fable: pool({ pct: 12.3, source: "plan" }) } };
out.usageFull = ev("usageHTML(__u, " + nowMs + ")");
out.usageEstimate = ev("usageHTML({ pools: { all: __u.pools.all, fable: { ...__u.pools.all, source: 'estimate', pct: 9 } } }, " + nowMs + ")");
out.usageNone = ev("usageHTML(null, " + nowMs + ")");
out.usageEmptyPools = ev("usageHTML({ pools: { all: null, fable: null } }, " + nowMs + ")");
const junk = [{ pct: "50", source: "plan" }, { pct: -1, source: "plan" }, { pct: 101, source: "plan" }, { pct: NaN, source: "plan" },
  { pct: 50, source: "guess" }, [], 7, "x"];
ctx.__junk = junk;
out.usageJunk = ev("__junk.map(j => usageHTML({ pools: { all: j, fable: j } }, " + nowMs + ").includes('no reading yet'))");
out.usageJunkBlock = ev("[7, 'x', [], { pools: 5 }].map(u => usageHTML(u, " + nowMs + ").includes('no reading yet'))");
out.usageHostile = ev(`usageHTML({ pools: { all: { pct: 50, source: "screenshot", read_at: '"><img src=x onerror=alert(1)>', reset_at: "<b>", forecast_at: 5 } } }, ${nowMs})`);
ctx.__rules = { mode: "boost", actual: 40, line: 52, drift: -12, checked_at: "2026-11-12T10:05:00+11:00" };
out.usageRules = ev(`usageHTML({ pools: {}, rules: __rules }, ${nowMs})`);
out.usageRulesOff = ev(`usageHTML({ pools: {}, rules: { mode: "off", reason: "no plan figure" } }, ${nowMs})`);
out.usageRulesNone = ev(`[undefined, null, 5, "x", { mode: "<img>" }, { mode: "toString" }].map(r => usageHTML({ pools: {}, rules: r }, ${nowMs}).includes("No check yet"))`);
out.usageRulesHostile = ev(`usageHTML({ pools: {}, rules: { mode: "off", reason: "<img src=x onerror=alert(1)>", actual: "<b>", checked_at: "<i>" } }, ${nowMs})`);
out.usageWeekend = ev(`usageHTML(null, Date.parse("2026-11-07T02:00:00Z"))`);  // Sat 1 pm: day 6, all 5 weekdays reserved
// JOBS tab (#1336)
const hqJob = { id: 41, state: "running", kind: "PR", number: 1309, job: "fix", workflow: "office-revise", runner: "DILSHAN-2", wants: "ubuntu-latest", minutes: 65 };
ctx.__job = hqJob;
out.jobRow = ev("jobRowHTML(__job, 41)");
out.jobRowHostile = ev(`jobRowHTML({ id: "1\\" onclick=\\"x", state: "nope", kind: "<b>", number: "<img src=x>", job: "<img src=x onerror=alert(1)>",
  workflow: "<script>", runner: "<img>", minutes: "x" }, null)`);
out.jobRefs = ev(`[{ kind: "PR", number: 5 }, { kind: "ticket", number: 6 }, { kind: null, number: null }].map(jobRef)`);
out.jobAges = ev("[0, 59, 60, 349].map(jobAge)");
out.jobWhere = ev(`[{ runner: "PRIVATE" }, { runner: "", wants: "macos-latest", state: "queued" }, { runner: "", wants: "", state: "queued" },
  { runner: "", wants: "ubuntu-latest", state: "blocked" }].map(jobWhere)`);
out.jobsList = ev("jobsListHTML({ running: [__job], waiting: [], counts: { running: 70, waiting: 0 } }, null)");
out.jobsEmpty = ev("jobsListHTML({ running: [], waiting: [] }, null)");
out.jobsBannerOk = ev("jobsBanner(false, 0)");
out.jobsBannerFirst = ev("jobsBanner(true, 0)");
out.jobsBannerLater = ev("jobsBanner(true, 1793885600000)");
out.jobNotes = ev(`(() => { const log = (lines, started = true) => ({ lines, started }), s = { pick: 1, log: null, logFailed: false, ended: false, logAt: 1793885600000 };
  return { none: jobLogNote({ ...s, pick: null }), loading: jobLogNote(s), waiting: jobLogNote({ ...s, log: log([], false) }), live: jobLogNote({ ...s, log: log(["a", "b"]) }),
    ended: jobLogNote({ ...s, log: log(["a"]), ended: true }), endedEmpty: jobLogNote({ ...s, log: log([], false), ended: true }),
    failed: jobLogNote({ ...s, logFailed: true }), failedLines: jobLogNote({ ...s, log: log(["a"]), logFailed: true }) } })()`);

// TICKETS tab (#1525): Done is the last 7 days of closed tickets by day, late cards say how late, and the data's time
const TK_NOW = Date.parse("2026-11-12T03:00:00Z");  // Thu 12 Nov, 2:00pm in Melbourne
const doneTk = (n, day, kind = "Feature") => ({ number: n, title: "done " + n, url: "https://github.com/a/b/issues/" + n,
  closed: day + ", 1:0" + (n % 10) + "pm", day, kind });
const tkData = { generated: "Thu 12 Nov, 1:53pm", generated_at: "2026-11-12T02:53:00Z", prs: [], working_now: [], settings: {},
  tickets: [ticket(1, { overdue: true, eta: "Sat 7 Nov, 4:04am", eta_iso: "2026-11-06T17:04:00+00:00" }),  // 5 days 10 h late
    ticket(2, { stage: "Working now", overdue: true, eta: "Wed 11 Nov, 1:00pm", eta_iso: "2026-11-11T02:00:00Z" }),  // 25 h
    ticket(3, { stage: "In review", overdue: true, eta: "Thu 12 Nov, 1:00pm", eta_iso: "2026-11-12T02:00:00Z" }),  // 1 h
    ticket(4, { eta: "Mon 16 Nov, 11:59pm", eta_iso: "2026-11-16T12:59:00Z" }), ticket(5), ticket(6, { overdue: true, eta: "Sat 7 Nov, 4:04am" }),
    ticket(7, { eta: "", eta_iso: "", eta_text: "earliest Wed 25 Nov 6pm, likely Thu 26 Nov 6pm" })],  // the office's own ETA lines (#1233)
  closed_recent: [doneTk(20, "Thu 12 Nov", "Bug"), doneTk(21, "Thu 12 Nov"), doneTk(22, "Wed 11 Nov"), doneTk(23, "Fri 6 Nov", "Bug")],
  merged_today: [{ number: 99, title: "merged", url: "", when: "Thu 12 Nov, 1:00pm" }] };
setData(tkData);
const tkCols = () => ev(`ticketCols(DATA, ${TK_NOW}).map(c => [c[0], c[1].map(t => [t.n, t.eta, !!t.late, t.day || ""])])`);
out.tkCols = tkCols();
out.tkHTML = ev(`ticketsHTML(DATA, "all", ${TK_NOW})`);
out.tkBugs = ev(`ticketsHTML(DATA, "bug", ${TK_NOW})`);
setData({ ...tkData, closed_recent: undefined, generated: undefined });  // an older data.json
out.tkOldCols = tkCols();
out.tkOldHTML = ev(`ticketsHTML(DATA, "all", ${TK_NOW})`);
setData({ ...tkData, closed_recent: [null, "x", doneTk(30, "Thu 12 Nov")] });  // odd rows are skipped, not thrown on
out.tkOddCols = tkCols();
ev("DATA = null;");
out.tkNoData = ev(`ticketsHTML(null, "all")`);
(async () => {
  // a picked job the capped list doesn't show: only the log reply's `done` may call it finished
  const els = new Map(), el = (id) => els.get(id) || els.set(id, { dataset: {}, querySelector: () => null, scrollHeight: 0, scrollTop: 0, clientHeight: 0 }).get(id);
  let done = false, reads = 0;
  Object.assign(ctx, { document: { getElementById: el, activeElement: null, hidden: false }, AbortController, setTimeout, clearTimeout,
    fetch: async (u) => { if (String(u).endsWith("/log")) reads += 1;
      return { ok: true, json: async () => (String(u).endsWith("/log") ? { ok: true, lines: ["a line"], started: true, done } : { ok: true, running: [ctx.__job], waiting: [], counts: { running: 61, waiting: 0 } }) }; } });
  ev("JOBS.pick = 999; JOBS.job = __job;");
  const state = () => ev("({ ended: JOBS.ended, note: jobLogNote(JOBS) })");
  await ev("jobsLoadList().then(jobsLoadLog)");
  const pushedOut = state();
  done = true;
  await ev("jobsLoadList().then(jobsLoadLog)");
  const reallyDone = state();
  await ev("jobsLoadList().then(jobsLoadLog)");
  out.jobFlow = { pushedOut, reallyDone, reads };
  // LIVE's reload chain (#1446): two loads at once share one fetch, and the next load is set 2 minutes after it ends
  const timers = [];
  let fetches = 0;
  Object.assign(ctx, { setTimeout: (fn, ms) => { timers.push(ms); return timers.length; }, clearTimeout: () => {},
    fetch: async (u) => { fetches += 1; return { ok: true, json: async () => (String(u).includes("history") ? { snapshots: [] } : { tickets: [], prs: [] }) }; } });
  ev("renderData = () => {}");
  await Promise.all([ev("loadData()"), ev("loadData()")]);
  out.reload = { fetches, timers, wait: ev("reloadAt - Date.now()"), idle: ev("loading === null"), next: ev("nextText(reloadAt - Date.now(), !!loading)") };
  // failure paths: a request that never answers (cut off after dataTimeoutMs), a refused request, and a render that
  // throws all still end the load and set the next one
  const after = async (fetch, render) => {
    const waits = [];
    Object.assign(ctx, { fetch, setTimeout: (fn, ms) => { waits.push([fn, ms]); return waits.length; }, clearTimeout: () => {} });
    ctx.__render = render;
    ev("DATA = null; failed = false; renderData = __render;");
    const load = ev("loadData()");
    waits.filter((w) => w[1] === ev("TOKENS.dataTimeoutMs")).forEach((w) => w[0]());
    await load.catch(() => {});
    return { timers: waits.map((w) => w[1]), idle: ev("loading === null"), failed: ev("failed") };
  };
  const ok = async (u) => ({ ok: true, json: async () => (String(u).includes("history") ? { snapshots: [] } : { tickets: [], prs: [] }) });
  out.reloadFails = {
    stalled: await after((u, o) => new Promise((_, no) => o.signal.addEventListener("abort", () => no(new Error("aborted")))), () => {}),
    refused: await after(async () => { throw new Error("offline"); }, () => {}),
    renderThrows: await after(ok, () => { throw new Error("render"); }),
  };
  console.log(JSON.stringify(out));
})();
