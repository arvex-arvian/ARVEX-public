"use strict";
/* ARVEX HQ: the live mic and echo "heart monitor" on the WATCH tab (#923).
 *
 * Reads ARVEX's own /levels WebSocket on this PC (arvex/levels.py): about 20 frames a second of
 * {t, mic, echo, threshold, room, state}, numbers only. It connects only while WATCH is open and the page is
 * visible, and only when HQ itself is opened on this PC (127.0.0.1 or localhost). The real guard is the exact Origin
 * list in arvex/server.py (is_allowed_levels_origin): browsers may let an https page open ws://127.0.0.1, so don't
 * widen that list thinking the browser blocks it. When the feed is down it says so and tries again every 5 s.
 *
 * hq.js puts <div id="lv-host"></div> in the WATCH tab and calls HQ_LEVELS.start() / stop() as the tab opens and
 * closes. The host can be rebuilt at any time (WATCH redraws every minute): the card is put back on the next frame.
 */
(function () {
  const PORT = 8765, PATH = "/levels"; // ARVEX_PORT's default
  const LOOPBACK = ["127.0.0.1", "localhost"];
  const WINDOW_MS = 30e3, RETRY_MS = 5e3, STALE_MS = 2e3, MAX_FRAMES = 1200; // 30 s at up to 40 frames a second
  const STATES = ["idle", "listening", "thinking", "speaking"];
  const NUMBERS = ["t", "mic", "echo", "threshold", "room"];
  const TOKENS = {
    bg: "#1a1020", grid: "rgba(255,255,255,.07)", text: "#8d8bb8",
    mic: "#4ade80", echo: "#b79cff", threshold: "#ffd27a",
    state: { idle: "rgba(141,139,184,.10)", listening: "rgba(63,212,255,.16)", thinking: "rgba(255,184,107,.16)", speaking: "rgba(183,156,255,.18)" },
    floor: 0.02, // the y scale never shrinks below this RMS, so room hiss doesn't fill the chart
  };
  const OFF_PC = "Open HQ on this PC to see the live levels.";
  const DOWN = "ARVEX not running";

  // the feed's address for a page on this host, or null when the page isn't on this PC
  function levelsUrl(hostname) {
    const h = String(hostname || "").toLowerCase();
    return LOOPBACK.includes(h) ? "ws://" + h + ":" + PORT + PATH : null;
  }

  // one frame from the socket, or null if it isn't exactly the shape arvex/levels.py sends
  function parseFrame(text) {
    let f;
    try { f = JSON.parse(text); } catch (e) { return null; }
    if (!f || typeof f !== "object" || Array.isArray(f)) return null;
    const keys = Object.keys(f);
    if (keys.length !== NUMBERS.length + 1 || !STATES.includes(f.state)) return null;
    const out = { state: f.state };
    for (const k of NUMBERS) {
      if (typeof f[k] !== "number" || !Number.isFinite(f[k]) || (k !== "t" && f[k] < 0)) return null;
      out[k] = f[k];
    }
    return out;
  }

  // add a frame seen at nowMs; keeps the last 30 s only (and never more than MAX_FRAMES)
  function keep(frames, frame, nowMs) {
    frames.push({ ...frame, at: nowMs });
    let cut = 0;
    while (cut < frames.length && nowMs - frames[cut].at > WINDOW_MS) cut++;
    if (frames.length - cut > MAX_FRAMES) cut = frames.length - MAX_FRAMES;
    if (cut) frames.splice(0, cut);
    return frames;
  }

  // the top of the y axis, and where a level sits on a square-root scale (quiet talk still shows)
  function scaleTop(frames) {
    let top = TOKENS.floor;
    for (const f of frames) top = Math.max(top, f.mic, f.echo, f.threshold);
    return top;
  }
  const yOf = (v, top, h) => h - Math.sqrt(Math.max(0, Math.min(1, v / top))) * (h - 8) - 4;

  // what the card says above the chart
  function statusText(S, nowMs) {
    if (S.url === null) return OFF_PC;
    if (!S.open) return S.ws ? "Connecting to ARVEX…" : DOWN;
    const last = S.frames[S.frames.length - 1];
    if (!last || nowMs - last.at > STALE_MS) return "Connected, waiting for levels…";
    return "Live · " + last.state + " · mic " + last.mic.toFixed(4) + " · echo " + last.echo.toFixed(4) + " · threshold " + last.threshold.toFixed(4);
  }

  const S = { on: false, ws: null, open: false, timer: null, raf: 0, frames: [], url: null, drawn: "" };

  function connect() {
    clearTimeout(S.timer);
    S.timer = null;
    if (!S.on || S.ws || document.hidden) return;
    S.url = levelsUrl(location.hostname);
    if (S.url === null) return; // the tailnet page: never connects
    let ws;
    try { ws = new WebSocket(S.url); } catch (e) { retry(); return; }
    S.ws = ws;
    ws.onopen = () => { if (S.ws === ws) S.open = true; };
    ws.onmessage = (m) => {
      if (S.ws !== ws) return;
      const f = parseFrame(m.data);
      if (f) keep(S.frames, f, Date.now());
      else if (globalThis.HQ_THEME) globalThis.HQ_THEME.onMessage(m.data); // ARVEX's theme message (#1239, hq-theme.js)
    };
    ws.onclose = () => { if (S.ws !== ws) return; S.ws = null; S.open = false; retry(); };
    ws.onerror = () => {}; // quiet: onclose follows and retries
  }
  function retry() { if (S.on && !document.hidden && !S.timer) S.timer = setTimeout(connect, RETRY_MS); }
  function disconnect() {
    clearTimeout(S.timer);
    S.timer = null;
    const ws = S.ws;
    S.ws = null;
    S.open = false;
    if (ws) try { ws.close(); } catch (e) { /* already closed */ }
  }

  function card(host) {
    host.innerHTML = '<div class="card" style="margin-top:12px"><h5>LIVE MIC AND ECHO</h5><div class="m" id="lv-st" aria-live="off"></div>'
      + '<canvas id="lv-cv" style="width:100%;height:180px;display:block;border-radius:10px" role="img" aria-label="Live mic level, echo level and barge-in threshold over the last 30 seconds"></canvas>'
      + '<div class="m" style="margin-top:6px"><span style="color:' + TOKENS.mic + '">━ your mic</span> · <span style="color:' + TOKENS.echo + '">━ ARVEX\'s echo</span> · <span style="color:' + TOKENS.threshold + '">┅ threshold</span> · background: idle, <span style="color:#3fd4ff">listening</span>, <span style="color:#ffb86b">thinking</span>, <span style="color:#b79cff">speaking</span> · last 30 s, square-root scale</div></div>';
  }

  function draw() {
    S.raf = 0;
    if (!S.on) return;
    S.raf = requestAnimationFrame(draw);
    const host = document.getElementById("lv-host");
    if (!host) return;
    if (!document.getElementById("lv-cv")) card(host);
    const now = Date.now(), st = document.getElementById("lv-st"), text = statusText(S, now);
    if (st && st.textContent !== text) st.textContent = text;
    const c = document.getElementById("lv-cv"), d = devicePixelRatio || 1, w = Math.round(c.clientWidth * d), h = Math.round(c.clientHeight * d);
    if (!w || !h) return;
    if (c.width !== w || c.height !== h) { c.width = w; c.height = h; }
    const x = c.getContext("2d"), F = S.frames;
    while (F.length && now - F[0].at > WINDOW_MS) F.shift();
    x.fillStyle = TOKENS.bg; x.fillRect(0, 0, w, h);
    const px = (at) => w - (now - at) / WINDOW_MS * w;
    for (let i = 0; i < F.length; i++) { // the state behind each stretch of the line
      const x1 = px(F[i].at), x2 = i + 1 < F.length ? px(F[i + 1].at) : w;
      x.fillStyle = TOKENS.state[F[i].state]; x.fillRect(x1, 0, Math.max(1, x2 - x1), h);
    }
    x.strokeStyle = TOKENS.grid; x.lineWidth = 1;
    for (let s = 5; s < 30; s += 5) { x.beginPath(); x.moveTo(px(now - s * 1e3), 0); x.lineTo(px(now - s * 1e3), h); x.stroke(); }
    const top = scaleTop(F);
    x.fillStyle = TOKENS.text; x.font = (10 * d) + "px sans-serif"; x.fillText(top.toFixed(3), 6, 14 * d); x.fillText("30 s ago", 6, h - 6); x.fillText("now", w - 26 * d, h - 6);
    if (F.length < 2) return;
    const line = (k, col, dash) => {
      x.strokeStyle = col; x.lineWidth = 2 * d; x.setLineDash(dash ? [6 * d, 5 * d] : []); x.beginPath();
      F.forEach((f, i) => { const y = yOf(f[k], top, h); i ? x.lineTo(px(f.at), y) : x.moveTo(px(f.at), y); });
      x.stroke(); x.setLineDash([]);
    };
    line("threshold", TOKENS.threshold, true); line("echo", TOKENS.echo, false); line("mic", TOKENS.mic, false);
  }

  function start() {
    if (S.on) return;
    S.on = true;
    S.url = levelsUrl(location.hostname);
    connect();
    if (!S.raf) S.raf = requestAnimationFrame(draw);
  }
  function stop() {
    S.on = false;
    disconnect();
    if (S.raf) cancelAnimationFrame(S.raf);
    S.raf = 0;
  }
  if (typeof document !== "undefined" && document.addEventListener) {
    document.addEventListener("visibilitychange", () => { if (!S.on) return; if (document.hidden) disconnect(); else connect(); });
  }

  globalThis.HQ_LEVELS = { start, stop, levelsUrl, parseFrame, keep, scaleTop, yOf, statusText, state: S, RETRY_MS, WINDOW_MS };
})();
