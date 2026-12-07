/* One of the other screens at startup: ?n=<screen number> plus its part of the sand (see stream.js).
   The screen stays black until the stream of sand reaches it, then the face page's mountain
   landscape gathers like sand behind it and stays. No numbers or text. While ARVEX sleeps it dims
   like the face; on waking it goes black and the new sand plays again (window.ArvexScreen.replay). */
(function () {
  "use strict";

  const params = new URLSearchParams(location.search);
  const number = (params.get("n") || "").replace(/\D/g, "").slice(0, 2) || "?";
  const calm = params.has("calm");  // reopened after the console left this screen: just the landscape
  const reach = window.ArvexSand && window.ArvexSand.arrival();
  const waits = params.get("wait") === "1";  // the wake show: black until its sand comes (#2010)
  const WAIT_MS = 120000;  // then the landscape anyway
  let at = waits ? Date.now() + WAIT_MS : calm ? Date.now() - 10000 : reach || Number(params.get("from")) || Date.now();
  if (waits) {  // a reload later must not wait again
    const url = new URL(window.location.href);
    url.searchParams.delete("wait");
    window.history.replaceState(null, "", url);
  }
  const canvas = document.getElementById("boot");
  const ctx = canvas.getContext("2d");
  const reducedMotion = window.matchMedia && window.matchMedia("(prefers-reduced-motion: reduce)").matches;
  document.title = `ARVEX screen ${number}`;  // ARVEX finds the window by this to keep it off the taskbar

  const FADE = 0.8;  // seconds for the black to fade once the sand arrives
  let w = 0, h = 0;

  function resize() {
    w = window.innerWidth; h = window.innerHeight;
    canvas.width = w; canvas.height = h;
  }

  function draw(t) {
    ctx.clearRect(0, 0, w, h);
    if (t >= FADE) return;
    ctx.fillStyle = `rgba(0,0,0,${t <= 0 ? 1 : 1 - t / FADE})`;  // black until the sand arrives
    ctx.fillRect(0, 0, w, h);
  }

  function frame() {
    const t = (Date.now() - at) / 1000;
    draw(reducedMotion ? FADE : t);  // reduced motion: just the landscape
    if (t < FADE && !reducedMotion) {
      if (t < 0) setTimeout(frame, Math.min(-t * 1000, 250));  // nothing changes while it waits
      else requestAnimationFrame(frame);
    }
  }

  window.addEventListener("resize", () => { resize(); draw(reducedMotion ? FADE : (Date.now() - at) / 1000); });
  resize();
  frame();

  // The landscape gathers like sand as the stream passes, then stays.
  const scene = window.ArvexFace ? new window.ArvexFace(document.getElementById("scene"), { scene: true, startAt: at }) : null;

  window.ArvexScreen = {
    /** Waking: black again until this sweep's sand reaches this screen, then the landscape gathers again. */
    replay(arrival) {
      at = arrival;
      if (scene) { scene.startAt = arrival; scene.replayIntro(); }
      frame();
    },
  };
})();

/* Closing a side screen: they have no taskbar button, so Esc (or a double-click) closes this one.
   They all close as soon as the face window is closed (the face stops being connected to ARVEX),
   and when ARVEX itself stops (its server stops answering). */
(function () {
  "use strict";
  // In ARVEX's own window (arvex/appwindow.py) the window closes itself; window.close() is for a browser tab.
  const close = () => (window.pywebview && window.pywebview.api ? window.pywebview.api.close() : window.close());
  window.addEventListener("keydown", (e) => { if (e.key === "Escape") close(); });
  window.addEventListener("dblclick", close);
  const GRACE_MS = 7000;  // above the face's 5 s reconnect backoff and FACE_RECONNECT_SECONDS (6 s) in main.py
  const POLL_MS = 500;  // often enough that the sand on waking (WAKE_LEAD_MS in arvex/screens.py) isn't missed
  const params = new URLSearchParams(location.search);
  const rect = (params.get("rect") || "").split(",").map(Number);
  let lastFrom = Number(params.get("from")) || Date.now();  // the sweep this window opened with is already playing
  const notesSign = window.ArvexNotesSign.create(document.getElementById("notes-sign"));
  const myNumber = (params.get("n") || "").replace(/\D/g, "").slice(0, 2);
  const gallery = document.getElementById("shop-gallery");
  const IMAGES = ["cover", "thumbnail", "preview"];  // the only names the server answers to
  let shownVersion = null;
  const tvBoard = window.ArvexTvBoard.create({ doc: document, send: () => {} });  // alerts and jobs on the TV (#84)

  /** The listing images: only on the screen /health names. New images load first, then replace the old ones. */
  function setShop(shop) {
    if (!shop || !myNumber || String(shop.screen) !== myNumber) {
      if (shownVersion !== null) { gallery.classList.remove("on"); shownVersion = null; }
      return;
    }
    const version = String(shop.v);
    if (version === shownVersion) return;
    shownVersion = version;
    const loaded = IMAGES.map((name) => new Promise((resolve, reject) => {
      const img = new Image();
      img.alt = name;
      img.onload = () => resolve(img);
      img.onerror = reject;
      img.src = `/shop/listing/${name}?v=${encodeURIComponent(version)}`;
    }));
    Promise.all(loaded).then((imgs) => {
      if (shownVersion !== version) return;  // hidden or replaced while loading
      document.getElementById("shop-title").textContent = String(shop.title || "") + " - listing draft";
      imgs.forEach((img, i) => document.getElementById(`shop-slot-${IMAGES[i]}`).replaceChildren(img));
      gallery.classList.add("on");
    }).catch(() => { if (shownVersion === version) shownVersion = null; });  // try again on the next poll
  }
  let faceSeen = false;
  let lastOk = Date.now();
  setInterval(() => {
    fetch("/health", { cache: "no-store" })
      .then((r) => r.json())
      .then((health) => {
        if (health.clients > 0) { faceSeen = true; lastOk = Date.now(); }
        else if (!faceSeen) lastOk = Date.now();  // the face is still opening
        document.body.classList.toggle("sleeping", health.state === "sleeping");
        notesSign.set(health.notes);
        setShop(health.shop);
        tvBoard.set(health.tv, myNumber);  // only when /health names this screen as the TV; redrawn when tv.v moves
        const sand = health.sand;
        if (sand && sand.from > lastFrom) {  // ARVEX woke up: play the new sweep across this screen
          lastFrom = sand.from;
          const arrival = window.ArvexSand && window.ArvexSand.play({ ...sand, rect });
          if (window.ArvexScreen) window.ArvexScreen.replay(arrival || Date.now());
        }
        document.body.classList.toggle("held", !!health.hold);  // after the replay above, which is black already
      })
      .catch(() => {})
      .finally(() => { if (Date.now() - lastOk > GRACE_MS) close(); });
  }, POLL_MS);
})();
