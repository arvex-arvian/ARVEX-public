/* The "ARVEX is stopped" page (#1579). The always-on starter (arvex/starter.py) serves it at the phone address /
 * while ARVEX's phone server doesn't answer. With this phone's paired token it asks the starter every 3 s whether
 * ARVEX is closed, starting or running, and Start opens ARVEX on the PC. Once ARVEX's own page answers at / again,
 * it reloads into it (at most once every 5 s). Without a token, or after the starter refuses it, there is no
 * button: "Pair this phone at the PC first". Text from the starter is shown with textContent only. */
"use strict";

(function (root) {
  const POLL_MS = 3000;
  const ASK_TIMEOUT_MS = 2500;
  const RELOAD_GAP_MS = 5000;  // ARVEX may answer / slowly while it loads: never a reload loop
  const TOKEN_KEY = "arvex-phone-token";  // the same key as web/phone/phone.js, on the same origin
  const RELOAD_KEY = "arvex-stopped-reloaded";
  const STATES = ["closed", "starting", "running"];
  const STATE_TEXT = { closed: "ARVEX is closed on the PC.", starting: "Starting…", running: "ARVEX is running. Opening…" };
  const NO_STARTER = "Can't reach the starter on the PC.";

  /* deps: byId, fetch, getToken, now(), setTimeout, clearTimeout, reload(), lastReload(), markReload(), makeAbort() */
  function create(deps) {
    const $ = deps.byId;
    let status = "";        // the starter's last answer, "" before one (or when it didn't give one)
    let starting = false;   // Start was tapped and taken: "Starting…" until the starter says running or closed
    let unpaired = true;    // no token on this phone, or the starter refused it: see begin()
    let note = "";
    let pollTimer = 0;
    let asking = false;
    let checking = false;

    function auth() { return { Authorization: `Bearer ${deps.getToken()}` }; }

    function render() {
      const busy = starting || status === "starting";
      $("pair").hidden = !unpaired;
      $("state").hidden = unpaired || !(status || starting);
      $("state").textContent = busy && status !== "running" ? STATE_TEXT.starting : (STATE_TEXT[status] || "");
      $("start").hidden = unpaired || busy || status === "running";
      $("note").hidden = !note;
      $("note").textContent = note;
    }

    async function call(url, method) {
      const abort = deps.makeAbort();
      const timer = deps.setTimeout(() => { if (abort) abort.abort(); }, ASK_TIMEOUT_MS);
      try {
        const response = await deps.fetch(url, { method, headers: auth(), signal: abort ? abort.signal : undefined });
        let body = {};
        try { body = await response.json(); } catch { /* not JSON: an error page on the way */ }
        return { code: response.status, body: body || {} };
      } catch {
        return { code: 0, body: {} };
      } finally {
        deps.clearTimeout(timer);
      }
    }

    async function ask() {
      pollTimer = 0;
      if (unpaired || asking) return;
      asking = true;
      // "/starter" is the path scripts/install-starter.bat gives the starter in `tailscale serve`.
      const { code, body } = await call("/starter/api/status", "GET");
      asking = false;
      if (code === 401 || code === 403) {
        unpaired = true;  // the PC forgot this phone: asking again would only add refusals to starter.log
        render();
        return;
      }
      if (code === 200 && body.ok && STATES.includes(body.status)) {
        status = body.status;
        if (note === NO_STARTER) note = "";  // a failed Start's reason stays until the next tap
        if (status === "closed") starting = false;  // never came up (or died while loading): Start again
        if (status === "running") await ready();
      } else if (code !== 429) {  // 429: asked too often this minute, the last answer still stands
        status = "";
        note = NO_STARTER;
      }
      render();
      pollTimer = deps.setTimeout(ask, POLL_MS);
    }

    // ARVEX says it runs; reload only once / is ARVEX's own page again (not this one), and not too often.
    async function ready() {
      if (checking) return;
      checking = true;
      try {
        const response = await deps.fetch("/", { cache: "no-store" });
        if (!response.ok || response.headers.get("X-Arvex-Stopped")) return;
        const last = Number(deps.lastReload()) || 0;
        if (deps.now() - last < RELOAD_GAP_MS) return;
        deps.markReload(deps.now());
        deps.reload();
      } catch { /* not answering yet: the next poll checks again */ } finally {
        checking = false;
      }
    }

    async function start() {
      if (unpaired || starting) return;
      starting = true;
      note = "";
      render();
      const { code, body } = await call("/starter/api/start", "POST");
      if (code === 401 || code === 403) {
        unpaired = true;
        starting = false;
      } else if (code !== 200 || !body.ok) {
        starting = false;
        note = typeof body.error === "string" ? body.error.slice(0, 200) : NO_STARTER;
      }
      render();
      if (!unpaired && !asking) {
        deps.clearTimeout(pollTimer);
        ask();
      }
    }

    function begin() {
      unpaired = !deps.getToken();
      render();
      ask();
    }

    return { begin, start };
  }

  root.ArvexStopped = { create, POLL_MS, RELOAD_GAP_MS, STATE_TEXT, NO_STARTER };

  if (typeof document !== "undefined" && document.getElementById("start")) {
    const store = (kind) => { try { return root[kind]; } catch { return null; } };  // private mode can refuse it
    const page = create({
      byId: (id) => document.getElementById(id),
      fetch: (...args) => root.fetch(...args),
      getToken: () => { try { return store("localStorage").getItem(TOKEN_KEY); } catch { return null; } },
      now: () => Date.now(),
      setTimeout: (fn, ms) => root.setTimeout(fn, ms),
      clearTimeout: (id) => root.clearTimeout(id),
      reload: () => root.location.reload(),
      lastReload: () => { try { return store("sessionStorage").getItem(RELOAD_KEY); } catch { return null; } },
      markReload: (at) => { try { store("sessionStorage").setItem(RELOAD_KEY, String(at)); } catch { /* private */ } },
      makeAbort: () => (typeof AbortController === "function" ? new AbortController() : null),
    });
    document.getElementById("start").addEventListener("click", () => page.start());
    page.begin();
  }
})(typeof window !== "undefined" ? window : globalThis);
