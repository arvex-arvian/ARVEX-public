/* The startup sand: one stream that starts on the first screen, sweeps through the others and
   ends in the face. Every ARVEX window draws only the part of the stream that is on its own
   screen, so together they look like one stream crossing the whole desk.

   A window gets its part in its address at startup, or (the face, on waking) from ARVEX:
   ?route=x,y;x,y;...  the points it passes, in desktop pixels (the same for every window)
   &rect=x,y,w,h       where this window's screen sits on the desktop
   &from=<epoch ms>    when the head leaves the first point
   &to=<epoch ms>      when it reaches the last one (in the face)

   Grain positions come from a fixed seed and the clock, so the windows agree without talking. */
(function () {
  "use strict";

  const reducedMotion = window.matchMedia && window.matchMedia("(prefers-reduced-motion: reduce)").matches;
  // Desktop pixels, so the stream is the same size on every screen.
  const TRAIL = 1500;     // length of the trail behind the head
  const SPREAD = 240;     // how wide the trail fans out at its tail
  const GRAINS = 260;
  const GLOW = 90;        // radius of the glowing head
  const BURST_MS = 600;   // the head fades where the stream ends, as the face's swirl-in takes over from it
  const CYAN = [120, 215, 255];
  const rgba = (c, a) => `rgba(${c[0]},${c[1]},${c[2]},${a})`;

  /** Draw this window's part of one sweep. `route` [[x, y], ...], `rect` [x, y, w, h], `from`/`to` epoch ms.
      Returns its arrival() (when the stream first reaches this screen), or null if it can't play. */
  function play({ route, rect, from, to }) {
    route = (route || []).filter((p) => p && p.length === 2 && p.every(Number.isFinite));
    const fresh = Math.abs(from - Date.now()) < 20000 && to > from;  // a stale link plays nothing
    if (route.length < 2 || !rect || rect.length !== 4 || !(rect[2] > 0 && rect[3] > 0) || !fresh || reducedMotion) {
      return null;
    }

    // A smooth path through the route (Catmull-Rom), as a polyline measured by length.
    const path = [];
    for (let i = 0; i < route.length - 1; i++) {
      const p0 = route[Math.max(0, i - 1)], p1 = route[i], p2 = route[i + 1], p3 = route[Math.min(route.length - 1, i + 2)];
      for (let k = 0; k < 32; k++) {
        const t = k / 32, t2 = t * t, t3 = t2 * t;
        const at = (j) => 0.5 * (2 * p1[j] + (p2[j] - p0[j]) * t + (2 * p0[j] - 5 * p1[j] + 4 * p2[j] - p3[j]) * t2
          + (3 * p1[j] - p0[j] - 3 * p2[j] + p3[j]) * t3);
        path.push([at(0), at(1)]);
      }
    }
    path.push(route[route.length - 1].slice());
    const lengths = [0];
    for (let i = 1; i < path.length; i++) {
      lengths.push(lengths[i - 1] + Math.hypot(path[i][0] - path[i - 1][0], path[i][1] - path[i - 1][1]));
    }
    const total = lengths[lengths.length - 1] || 1;

    // Point and direction `s` pixels along the path.
    function pointAt(s) {
      s = Math.min(total, Math.max(0, s));
      let lo = 1, hi = lengths.length - 1;
      while (lo < hi) { const mid = (lo + hi) >> 1; if (lengths[mid] < s) lo = mid + 1; else hi = mid; }
      const a = path[lo - 1], b = path[lo];
      const span = lengths[lo] - lengths[lo - 1] || 1;
      const f = (s - lengths[lo - 1]) / span;
      const dx = (b[0] - a[0]) / span, dy = (b[1] - a[1]) / span;
      return [a[0] + (b[0] - a[0]) * f, a[1] + (b[1] - a[1]) * f, dx, dy];
    }

    // How far along the head is: it eases in, then keeps going past the end so the trail drains into the face.
    const duration = to - from;
    function headAt(now) {
      const u = (now - from) / duration;
      if (u <= 0) return 0;
      if (u < 1) return total * (0.5 * u + 0.5 * u * u * (3 - 2 * u));
      return total * (1 + 0.5 * (u - 1));
    }

    let seed = 20261026;
    const rand = () => { seed = (seed * 1664525 + 1013904223) >>> 0; return seed / 4294967296; };
    const grains = Array.from({ length: GRAINS }, () => ({
      lag: Math.pow(rand(), 1.6) * TRAIL,  // most grains stay close behind the head
      side: rand() * 2 - 1,
      phase: rand() * Math.PI * 2,
      size: 1.5 + rand() * 2,
      bright: 0.5 + rand() * 0.5,
    }));

    /** When the stream first reaches this window's screen (epoch ms), or null if it never does. */
    function arrival() {
      for (let k = 0; k <= 400; k++) {
        const now = from + (k / 400) * duration;
        const [x, y] = pointAt(headAt(now));
        if (x >= rect[0] && x <= rect[0] + rect[2] && y >= rect[1] && y <= rect[1] + rect[3]) return now;
      }
      return null;
    }

    const old = document.getElementById("sand");
    if (old) old.remove();  // a new sweep replaces one still draining
    const canvas = document.createElement("canvas");
    canvas.id = "sand";
    canvas.setAttribute("aria-hidden", "true");
    Object.assign(canvas.style, { position: "fixed", inset: "0", width: "100vw", height: "100vh", zIndex: "50", pointerEvents: "none" });
    document.body.appendChild(canvas);
    const ctx = canvas.getContext("2d");
    let w = 0, h = 0, scale = 1;
    function resize() {
      w = window.innerWidth; h = window.innerHeight;
      canvas.width = w; canvas.height = h;  // one canvas pixel per CSS pixel: light on a laptop GPU
      scale = w / rect[2];
    }
    window.addEventListener("resize", resize);
    resize();

    const local = (x, y) => [(x - rect[0]) * scale, (y - rect[1]) * scale];
    let dirty = null;  // only the part drawn last frame is cleared, not the whole big screen

    function draw(now) {
      if (dirty) ctx.clearRect(dirty[0], dirty[1], dirty[2] - dirty[0], dirty[3] - dirty[1]);
      dirty = null;
      const grow = (x, y, r) => {
        if (x + r < 0 || y + r < 0 || x - r > w || y - r > h) return false;
        dirty = dirty || [x - r, y - r, x + r, y + r];
        dirty[0] = Math.max(0, Math.min(dirty[0], x - r)); dirty[1] = Math.max(0, Math.min(dirty[1], y - r));
        dirty[2] = Math.min(w, Math.max(dirty[2], x + r)); dirty[3] = Math.min(h, Math.max(dirty[3], y + r));
        return true;
      };
      const head = headAt(now);
      const t = now / 1000;

      ctx.globalCompositeOperation = "lighter";
      for (const g of grains) {
        const s = head - g.lag;
        if (s <= 0 || s >= total) continue;  // not out yet, or already in the face
        const along = g.lag / TRAIL;
        const [px, py, dx, dy] = pointAt(s);
        const off = g.side * SPREAD * (0.06 + 0.94 * along) + Math.sin(t * 2.3 + g.phase) * 14 * along;
        const [x, y] = local(px - dy * off, py + dx * off);
        const r = Math.max(1, g.size * scale);
        if (!grow(x, y, r + 1)) continue;
        ctx.fillStyle = rgba(CYAN, g.bright * Math.pow(1 - along, 0.7) * (0.75 + 0.25 * Math.sin(t * 9 + g.phase)));
        ctx.fillRect(x - r / 2, y - r / 2, r, r);
      }

      // The glowing head; where the stream ends it fades into the face's own point of light.
      const past = now - to;
      const [hx, hy] = pointAt(head);
      const [x, y] = local(hx, hy);
      const fade = past > 0 ? Math.max(0, 1 - past / BURST_MS) : 1;
      const radius = GLOW * scale;
      if (fade > 0 && grow(x, y, radius)) {
        const glow = ctx.createRadialGradient(x, y, 0, x, y, radius);
        glow.addColorStop(0, rgba([235, 250, 255], 0.95 * fade));
        glow.addColorStop(0.12, rgba(CYAN, 0.7 * fade));
        glow.addColorStop(1, rgba(CYAN, 0));
        ctx.fillStyle = glow;
        ctx.fillRect(x - radius, y - radius, radius * 2, radius * 2);
        ctx.fillStyle = rgba([235, 250, 255], 0.8 * fade);
        ctx.fillRect(x - radius * 0.35, y - 1, radius * 0.7, 2);  // a thin flare across the head
      }
      ctx.globalCompositeOperation = "source-over";
      return fade > 0 || head - TRAIL < total;
    }

    function frame() {
      if (canvas.isConnected && draw(Date.now())) { requestAnimationFrame(frame); return; }
      canvas.remove();  // all done (or replaced by a newer sweep): nothing left to draw on this screen
      window.removeEventListener("resize", resize);
    }
    setTimeout(() => requestAnimationFrame(frame), Math.max(0, from - Date.now()));
    return arrival;
  }

  const params = new URLSearchParams(location.search);
  const nums = (text, sep) => (text || "").split(sep).map(Number);
  const fromAddress = params.has("route") && play({
    route: (params.get("route") || "").split(";").map((p) => nums(p, ",")),
    rect: nums(params.get("rect"), ","),
    from: Number(params.get("from")),
    to: Number(params.get("to")),
  });
  window.ArvexSand = {
    arrival: () => (fromAddress ? fromAddress() : null),
    /** Play a sweep sent later (waking). Returns when it reaches this screen (epoch ms), else null. */
    play: (sweep) => { const reach = play(sweep); return reach ? reach() : null; },
  };
})();
