/* ARVEX Air Control for HQ (#1207 follow-up): control any HQ tab with your hand in front of the camera.
 *
 * Wire-in: <script type="module" src="hq-hand.js"></script> anywhere in the HQ page. It adds a "Hand" button
 * (bottom-right). Tap it, allow the camera, then:
 *   point = move the glowing cursor
 *   quick pinch (thumb + index) = tap / select whatever is under the cursor (a card)
 *   pinch, hold and move = drag (the same pointer events a finger or mouse drag sends, so CARDS drag #1198 works)
 *   open the pinch = drop      hide your hand = stop      tap "Hand" again = camera off
 * On CARDS and MAP the gestures from Dilshan's video are used instead (#1218, rules in hq-gestures.js):
 *   flat hand swiped left/right = next card or group   five fingertips pinched = select   burst open = expand / open the
 *   drawer   pinch again = close. A tab joins by setting window.HQ_CARDS / HQ_MAP = {on, step, pick, open, isOpen, close}.
 *
 * It sends real PointerEvent + MouseEvent + click to document.elementFromPoint, so page code needs no changes.
 * Camera is off until the button is pressed, frames never leave the device (MediaPipe runs in the browser).
 * Needs HTTPS (HQ on Tailscale is fine). Override the button spot with window.HQ_HAND = {right:16,bottom:16}.
 */
const VER = '0.10.14';
const LIB = `https://cdn.jsdelivr.net/npm/@mediapipe/tasks-vision@${VER}`;
const MODEL = 'https://storage.googleapis.com/mediapipe-models/hand_landmarker/hand_landmarker/float16/1/hand_landmarker.task';
const PINCH_ON = 0.28, PINCH_OFF = 0.42, DRAG_START = 0.012; // same rules as prototypes/air-control/gestures.py
const BOX = [0.15, 0.10, 0.85, 0.75]; // part of the camera frame that maps to the whole page
const PID = 77; // pointerId for our synthetic pointer

const opts = Object.assign({ right: 16, bottom: 16 }, window.HQ_HAND || {});
const css = `
.hqh-btn{position:fixed;right:calc(${opts.right}px + env(safe-area-inset-right,0px));bottom:calc(${opts.bottom}px + env(safe-area-inset-bottom,0px));
  z-index:2147483000;font:600 13px system-ui,sans-serif;color:#43e0ff;background:rgba(6,11,16,.85);border:1px solid #43e0ff;
  border-radius:999px;padding:9px 14px;cursor:pointer;backdrop-filter:blur(6px)}
.hqh-btn[aria-pressed=true]{background:#43e0ff;color:#060b10}
.hqh-cam{position:fixed;right:calc(${opts.right}px + env(safe-area-inset-right,0px));bottom:calc(${opts.bottom + 48}px + env(safe-area-inset-bottom,0px));
  width:120px;height:90px;object-fit:cover;transform:scaleX(-1);border:1px solid #1d3a4c;border-radius:6px;z-index:2147483000;opacity:.8}
.hqh-dot{position:fixed;left:0;top:0;width:18px;height:18px;margin:-9px 0 0 -9px;border-radius:50%;background:#43e0ff;
  box-shadow:0 0 16px #43e0ff,0 0 4px #fff inset;pointer-events:none;z-index:2147483001;transition:width .12s,height .12s,margin .12s,background .12s}
.hqh-dot.pinch{width:12px;height:12px;margin:-6px 0 0 -6px;outline:2px solid #43e0ff;outline-offset:8px}
.hqh-dot.drag{background:#ffb347;box-shadow:0 0 18px #ffb347;outline-color:#ffb347}
.hqh-tip{position:fixed;left:50%;transform:translateX(-50%);bottom:calc(${opts.bottom + 6}px + env(safe-area-inset-bottom,0px));
  z-index:2147483000;font:500 12px ui-monospace,monospace;color:#d7eef5;background:rgba(6,11,16,.85);padding:6px 10px;border-radius:4px;pointer-events:none}
@media (prefers-reduced-motion:reduce){.hqh-dot{transition:none}}`;
document.head.append(Object.assign(document.createElement('style'), { textContent: css }));

const btn = Object.assign(document.createElement('button'), { className: 'hqh-btn', textContent: '✋ Hand', type: 'button' });
btn.setAttribute('aria-pressed', 'false');
btn.title = 'Control HQ with your hand (camera)';
const video = Object.assign(document.createElement('video'), { className: 'hqh-cam', playsInline: true, muted: true, hidden: true });
const dot = Object.assign(document.createElement('div'), { className: 'hqh-dot', hidden: true });
const tip = Object.assign(document.createElement('div'), { className: 'hqh-tip', hidden: true });
document.body.append(btn, video, dot, tip);

let on = false, stream = null, tracker = null, raf = 0, feed = null, itemsIn = null;  // itemsIn: the CARDS or MAP hook in use
let pinched = false, dragging = false, start = null, target = null, sm = null, tipTimer = 0;
let rearm = false;  // left CARDS/MAP with fingers pinched: the hand must open once before a pinch taps (#1216)

function say(text, ms = 2500) { tip.textContent = text; tip.hidden = false; clearTimeout(tipTimer); if (ms) tipTimer = setTimeout(() => { tip.hidden = true; }, ms); }

function fire(type, x, y, el, buttons) {
  const base = { bubbles: true, cancelable: true, composed: true, clientX: x, clientY: y, screenX: x, screenY: y, view: window,
    button: 0, buttons };
  if (type.startsWith('pointer')) {
    el.dispatchEvent(new PointerEvent(type, { ...base, pointerId: PID, pointerType: 'mouse', isPrimary: true,
      pressure: buttons ? 0.5 : 0, width: 1, height: 1 }));
  } else {
    el.dispatchEvent(new MouseEvent(type, base));
  }
}
const under = (x, y) => document.elementFromPoint(x, y) || document.body;

function press(x, y) {
  pinched = true; start = { x, y }; target = under(x, y);
  fire('pointerdown', x, y, target, 1); fire('mousedown', x, y, target, 1);
  dot.classList.add('pinch');
}
function moveTo(x, y) {
  dot.style.transform = `translate(${x}px,${y}px)`;
  const el = pinched ? target : under(x, y); // while pressed, events go to the pressed element like a captured pointer
  if (pinched && !dragging && Math.hypot(x - start.x, y - start.y) / innerWidth > DRAG_START) {
    dragging = true; dot.classList.add('drag'); say('dragging · open your fingers to drop', 0);
  }
  fire('pointermove', x, y, el, pinched ? 1 : 0); fire('mousemove', x, y, el, pinched ? 1 : 0);
  if (pinched && dragging) { // let pages that listen on window/document follow too
    const drop = under(x, y);
    if (drop !== el) { fire('pointerover', x, y, drop, 1); }
  }
}
function release(x, y) {
  if (!pinched) return;
  const el = dragging ? under(x, y) : target;
  fire('pointerup', x, y, target, 0); fire('mouseup', x, y, el, 0);
  if (!dragging) { fire('click', x, y, target, 0); say('tap'); } else { say('dropped'); }
  pinched = dragging = false; target = null; dot.classList.remove('pinch', 'drag');
}

// The model load, kept apart so tests can swap in a fake HandLandmarker (useLoader below)
let loadTracker = async () => {
  const vis = await import(`${LIB}/vision_bundle.mjs`);
  const files = await vis.FilesetResolver.forVisionTasks(`${LIB}/wasm`);
  return vis.HandLandmarker.createFromOptions(files, {
    baseOptions: { modelAssetPath: MODEL, delegate: 'GPU' }, runningMode: 'VIDEO', numHands: 1 });
};
function closeTracker(t) { try { if (t) t.close(); } catch (e) { /* already closed: nothing left to free */ } }

// Each start gets a number; stop() bumps it, so a camera or model that finishes loading after Hand was
// turned off (or a second, quicker tap) is stopped at once instead of staying on behind an "off" button.
let gen = 0;
async function start_() {
  const my = ++gen;
  const stale = () => my !== gen || !on;
  say('starting camera…', 0);
  let s;
  try {
    s = await navigator.mediaDevices.getUserMedia({ video: { facingMode: 'user', width: 640, height: 480 }, audio: false });
  } catch (e) {
    if (stale()) return;
    say(location.protocol === 'https:' ? 'camera not allowed' : 'camera needs the https HQ link'); return stop();
  }
  if (stale()) { s.getTracks().forEach(t => t.stop()); return; }
  stream = s; video.srcObject = stream; video.hidden = false; await video.play().catch(() => {});
  if (stale()) return;
  let t;
  try { t = await loadTracker(); } catch (e) { if (stale()) return; say('hand model could not load'); return stop(); }
  if (stale()) { closeTracker(t); return; }  // loaded after Hand went off (or a newer tap): free it, never keep it
  tracker = t; dot.hidden = false; feed = window.HQ_GESTURES ? window.HQ_GESTURES.tracker() : null;
  say(cardMode() ? CARDS_HINT : 'point to move · pinch to tap · pinch + move to drag');
  loop();
}
// The hand left the frame mid-pinch: let go without a tap, so a hand leaving never clicks by accident.
function cancel(x, y) {
  if (!pinched) return;
  fire('pointercancel', x, y, target, 0); fire('mouseup', x, y, target, 0);
  pinched = dragging = false; target = null; dot.classList.remove('pinch', 'drag');
}
function stop() {
  gen++;
  on = false; btn.setAttribute('aria-pressed', 'false'); cancelAnimationFrame(raf);
  if (pinched && sm) cancel(sm.x, sm.y);
  if (stream) stream.getTracks().forEach(t => t.stop());
  closeTracker(tracker);
  stream = null; tracker = null; video.hidden = true; dot.hidden = true; sm = null;
  if (itemsIn) itemsIn.pick(false);
  feed = null; itemsIn = null; rearm = false; dot.classList.remove('pinch');
}
// CARDS and MAP (#1218): swipe, five-finger pinch and open hand drive the tab's items instead of the pointer.
const CARDS_HINT = 'flick your fingers left or right to move · pinch all fingers to select · flick your hand wide open to expand';
const itemsTab = () => feed ? [window.HQ_CARDS, window.HQ_MAP].find(t => t && t.on()) || null : null;
const cardMode = () => !!itemsTab();
function cards(p, now) {
  const C = itemsTab();
  if (itemsIn !== C) { if (itemsIn) itemsIn.pick(false); itemsIn = C; feed = window.HQ_GESTURES.tracker(); dot.classList.remove('pinch');
    if (pinched && sm) cancel(sm.x, sm.y); say(CARDS_HINT); }
  if (p) { // the dot follows the palm, so you can see the hand is tracked
    const m = [0, 5, 9, 13, 17].reduce((a, i) => ({ x: a.x + p[i].x / 5, y: a.y + p[i].y / 5 }), { x: 0, y: 0 });  // palm, in 0..1
    sm = { x: Math.min(Math.max(1 - m.x, 0), 1) * (innerWidth - 1), y: Math.min(Math.max(m.y, 0), 1) * (innerHeight - 1) };
    dot.style.transform = `translate(${sm.x}px,${sm.y}px)`; dot.style.opacity = '1';
  } else { sm = null; dot.style.opacity = '.3'; }
  const aspect = video.videoWidth ? video.videoHeight / video.videoWidth : 0.75;  // a portrait phone camera is 1.33 (#1225)
  for (const a of feed(p, now, C.isOpen(), aspect)) {
    if (a.act === 'step') { C.step(a.dir); say(a.dir > 0 ? 'swipe ›' : '‹ swipe', 900); }
    else if (a.act === 'select') { C.pick(true); dot.classList.add('pinch'); say('selected · flick your hand wide open to expand'); }
    else if (a.act === 'unselect') { C.pick(false); dot.classList.remove('pinch'); }
    else if (a.act === 'expand') { dot.classList.remove('pinch'); C.open(); say('expanded · pinch all fingers to close'); }
    else if (a.act === 'close') { C.close(); say('closed', 1200); }
  }
}
// One camera frame: p is the hand's 21 landmarks, or undefined when no hand is seen
function frame(p, now) {
  if (cardMode()) cards(p, now);
  else if (itemsIn) { itemsIn.pick(false); itemsIn = null; dot.classList.remove('pinch'); rearm = true; }
  else if (!p) { if (pinched && sm) cancel(sm.x, sm.y); sm = null; dot.style.opacity = '.3'; }
  else {
    dot.style.opacity = '1';
    const u = Math.min(Math.max((1 - p[8].x - BOX[0]) / (BOX[2] - BOX[0]), 0), 1);
    const v = Math.min(Math.max((p[8].y - BOX[1]) / (BOX[3] - BOX[1]), 0), 1);
    const tx = u * (innerWidth - 1), ty = v * (innerHeight - 1);
    if (!sm) sm = { x: tx, y: ty };
    else { const a = 0.15 + 0.55 * Math.min(Math.hypot(tx - sm.x, ty - sm.y) / 60, 1); sm.x += a * (tx - sm.x); sm.y += a * (ty - sm.y); }
    const size = Math.hypot(p[0].x - p[9].x, p[0].y - p[9].y) || 1e-6;
    const gap = Math.hypot(p[4].x - p[8].x, p[4].y - p[8].y) / size;
    if (rearm && gap > PINCH_OFF) rearm = false;
    if (!pinched && !rearm && gap < PINCH_ON) press(sm.x, sm.y);
    moveTo(sm.x, sm.y);
    if (pinched && gap > PINCH_OFF) release(sm.x, sm.y);
  }
}
function loop() {
  if (!on || !tracker) return;
  const now = performance.now();
  if (video.readyState >= 2) {
    const r = tracker.detectForVideo(video, now);
    frame(r.landmarks && r.landmarks[0], now);
  }
  raf = requestAnimationFrame(loop);
}
btn.addEventListener('click', () => {
  on = !on; btn.setAttribute('aria-pressed', String(on));
  if (on) start_(); else { stop(); say('hand control off'); }
});
document.addEventListener('visibilitychange', () => { if (document.hidden && on) { stop(); } });
// test hook: lets the HQ test page (and tests/hand_glue_harness.js) drive the same code path without a camera
window.__hqHand = { press, moveTo, release, cards, frame, start: start_, stop, useLoader: fn => { loadTracker = fn; },
  state: () => ({ on, tracker, pinched, dragging, itemsIn }) };
