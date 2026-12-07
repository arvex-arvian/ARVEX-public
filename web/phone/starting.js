/* While ARVEX is offline, the iPhone app asks the PC's always-on starter (arvex/starter.py, GET
 * /starter/api/status, issue #930) whether ARVEX is closed, starting or running.
 * Starting: "ARVEX is starting…" with a spinner, and no Start button. Closed, running, or no answer from
 * the starter: the Start button shows after a few seconds offline, as before. Starting for about 2 min:
 * "ARVEX didn't finish starting", and the button comes back. That stays if the starter then says closed
 * (ARVEX died while loading). The page keeps reconnecting by itself. */
"use strict";

(function (root) {
  const POLL_MS = 3000;
  const ASK_TIMEOUT_MS = 2500;
  const START_AFTER_MS = 4000;  // a quick reconnect doesn't flash the button
  // A little under the 2 min the starter keeps saying "starting" after it opens run.bat (START_GAP, arvex/starter.py):
  // a start that dies while loading is then caught before the starter turns to "closed". A test keeps the two apart.
  const STUCK_MS = 110000;
  const STARTING_TEXT = "ARVEX is starting…";
  const STUCK_TEXT = "ARVEX didn't finish starting";
  const STATES = ["closed", "starting", "running"];

  /* deps: byId, fetch, getToken, now(), setTimeout, clearTimeout, makeAbort() (an AbortController, or null) */
  function create(deps) {
    const $ = deps.byId;
    let offline = false;
    let waited = false;       // offline long enough for the button
    let status = "";          // the starter's last answer, "" when it didn't give one
    let startingSince = null; // when this offline spell first heard "starting"
    let stuck = false;        // gave up waiting (STUCK_MS); a "closed" after that keeps it: ARVEX died while loading
    let unpaired = false;     // the starter refused this token (401), so asking has stopped: see ask()
    let pollTimer = 0;
    let buttonTimer = 0;
    let asking = false;

    function render() {
      const starting = offline && status === "starting";
      $("starting").hidden = !(starting || stuck);
      $("starting").classList.toggle("stuck", stuck);
      $("starting-text").textContent = stuck ? STUCK_TEXT : STARTING_TEXT;
      $("start").hidden = !(offline && waited && deps.getToken() && (!starting || stuck));
    }

    async function ask() {
      pollTimer = 0;
      if (!offline || asking || unpaired) return;
      const token = deps.getToken();
      if (token) {
        asking = true;
        const abort = deps.makeAbort();
        const timer = deps.setTimeout(() => { if (abort) abort.abort(); }, ASK_TIMEOUT_MS);
        let code = 0;
        let heard = "";
        try {
          // "/starter" is the path scripts/install-starter.bat gives the starter in `tailscale serve`.
          const response = await deps.fetch("/starter/api/status", {
            headers: { Authorization: `Bearer ${token}` }, signal: abort ? abort.signal : undefined,
          });
          code = response.status;
          const body = response.ok ? await response.json() : {};
          if (body && body.ok && STATES.includes(body.status)) heard = body.status;
        } catch { /* the PC or the starter isn't there: behave as before */ }
        deps.clearTimeout(timer);
        asking = false;
        if (!offline) return;
        if (code === 429) heard = status;  // asked too often this minute: the last answer still stands
        // 401: the PC forgot this phone. Each ask would only add a refusal to starter.log, so stop until the
        // link is back or a Start tap works. The button shows as before, and tapping it says to pair again.
        if (code === 401) unpaired = true;
        status = heard;
        const fresh = heard === "starting" && startingSince === null;
        if (fresh) startingSince = deps.now();
        else if (heard && heard !== "starting") startingSince = null;
        if (fresh || heard === "running") stuck = false;  // up, or on its way again
        if (heard === "starting" && deps.now() - startingSince > STUCK_MS) stuck = true;
        render();
        if (unpaired) return;
      }
      pollTimer = deps.setTimeout(ask, POLL_MS);
    }

    function setOnline(online) {
      if (online) {
        offline = false;
        waited = false;
        status = "";
        startingSince = null;
        stuck = false;
        unpaired = false;
        deps.clearTimeout(pollTimer);
        deps.clearTimeout(buttonTimer);
        pollTimer = buttonTimer = 0;
        render();
        return;
      }
      if (offline) return;  // already offline: keep the timers and the 2-min clock running
      offline = true;
      buttonTimer = deps.setTimeout(() => { waited = true; render(); }, START_AFTER_MS);
      render();
      ask();
    }

    // The Start button just opened run.bat: the 2-min clock starts again, and the starter is asked now.
    // The starter took this token for the start, so asking goes on even after an earlier 401.
    function started() {
      startingSince = null;
      stuck = false;
      unpaired = false;
      if (!offline || asking) return;  // a question already on its way asks again when it's answered
      deps.clearTimeout(pollTimer);
      ask();
    }

    return { setOnline, started };
  }

  root.ArvexStarting = { create, POLL_MS, START_AFTER_MS, STUCK_MS, STARTING_TEXT, STUCK_TEXT };
})(typeof window !== "undefined" ? window : globalThis);
