/* The iPhone app's Dashboard: what the PC is doing right now, and one big Stop (issue #114).
 * Read-only. It loads GET /api/dashboard, refreshes while the page is visible, and sends the same
 * `stop_all` the Stop chip sends. There is no resume here: only the PC turns tools back on.
 * Everything from the PC is written with textContent, never innerHTML. */
"use strict";

(function (root) {
  const REFRESH_MS = 5000;   // how often the numbers refresh while the Dashboard is showing
  const TIMEOUT_MS = 4000;   // a PC that doesn't answer in this long is "offline"
  const PAUSED_TEXT = "Tools stopped. Resume at the PC.";

  function ago(seconds) {
    const s = Math.max(0, Math.round(Number(seconds) || 0));
    if (s < 60) return "just now";
    const m = Math.round(s / 60);
    if (m < 60) return `${m} min`;
    const h = Math.floor(m / 60);
    return h < 24 ? `${h} h` : `${Math.floor(h / 24)} d`;
  }

  function clock(date) {
    return date.toLocaleTimeString([], { hour: "2-digit", minute: "2-digit", second: "2-digit" });
  }

  function actionTime(iso) {
    const date = new Date(iso);
    return Number.isNaN(date.getTime()) ? "" : date.toLocaleTimeString([], { hour: "2-digit", minute: "2-digit" });
  }

  /* deps: byId, createElement, fetch, getToken, sendStopAll() -> boolean, isPageVisible(), now(), setTimeout, clearTimeout */
  function create(deps) {
    const $ = deps.byId;
    let showing = false;
    let timer = 0;
    let busy = false;
    let paused = false;
    let lastOk = null;      // when the numbers on screen were read
    let generation = 0;     // a late answer from an earlier poll is ignored

    function fill(listId, emptyText, rows) {
      const list = $(listId);
      list.replaceChildren();
      if (!rows.length) {
        const item = deps.createElement("li");
        item.className = "empty";
        item.textContent = emptyText;
        list.append(item);
        return;
      }
      for (const [name, detail] of rows) {
        const item = deps.createElement("li");
        const left = deps.createElement("span");
        const right = deps.createElement("span");
        left.textContent = name;
        right.textContent = detail;
        right.className = "detail";
        item.append(left, right);
        list.append(item);
      }
    }

    function showPaused() {
      $("dash-paused").hidden = !paused;
      $("dash-paused").textContent = paused ? PAUSED_TEXT : "";
      $("dash-stop").disabled = paused;
    }

    function showLive(data) {
      paused = !!data.paused;
      lastOk = deps.now();
      $("dash-live").hidden = false;
      $("dash-offline").hidden = true;
      const battery = data.battery;
      $("dash-battery").textContent = battery && typeof battery.percent === "number"
        ? `${battery.percent}%${battery.plugged_in ? " (plugged in)" : ""}` : "No battery";
      $("dash-cpu").textContent = typeof data.cpu === "number" ? `${Math.round(data.cpu)}%` : "n/a";
      $("dash-memory").textContent = typeof data.memory === "number" ? `${Math.round(data.memory)}%` : "n/a";
      const mouse = data.mouse || {};
      const word = (v) => (v === "linked" || v === "not linked" ? v : "unknown");
      $("dash-mouse").textContent = `DILSHAN ${word(mouse.DILSHAN)}, PRIVATE ${word(mouse.PRIVATE)}`;
      fill("dash-jobs", "No jobs running", (data.jobs || []).map((j) => [String(j.label), `${j.status}, ${ago(j.age)}`]));
      fill("dash-watchers", "Not watching anything", (data.watchers || []).map((w) => [String(w.label), ago(w.age)]));
      fill("dash-actions", "No actions yet",
        (data.recent_actions || []).map((a) => [`${actionTime(a.time)} ${a.tool}`.trim(),
          String(a.decision) + (a.source === "phone" ? " · phone" : "")]));
      fill("dash-speed", "No replies timed yet",
        (data.speed || []).map((r) => [`${r.time} ${r.slow ? "Slow" : "OK"} ${r.total} s`, String(r.reason)]));
      $("dash-updated").textContent = `Updated ${clock(new Date(lastOk))}`;
      showPaused();
    }

    // Offline: the numbers are hidden, never left on screen as if they were live.
    function showOffline(unpaired) {
      $("dash-live").hidden = true;
      $("dash-offline").hidden = false;
      $("dash-offline-title").textContent = unpaired ? "Pair this phone again" : "PC offline";
      $("dash-offline-time").textContent = lastOk === null ? "Not updated yet" : `Last updated ${clock(new Date(lastOk))}`;
    }

    async function load() {
      if (busy) return;
      busy = true;
      const mine = ++generation;
      const controller = typeof AbortController === "function" ? new AbortController() : null;
      const abort = deps.setTimeout(() => controller && controller.abort(), TIMEOUT_MS);
      try {
        const response = await deps.fetch("/api/dashboard", {
          headers: { Authorization: `Bearer ${deps.getToken()}` }, cache: "no-store",
          signal: controller ? controller.signal : undefined,
        });
        if (mine !== generation) return;
        if (!response.ok) { showOffline(response.status === 401); return; }
        const data = await response.json();
        if (mine !== generation) return;
        showLive(data);
      } catch {
        if (mine === generation) showOffline(false);
      } finally {
        deps.clearTimeout(abort);
        busy = false;
      }
    }

    function schedule() {
      deps.clearTimeout(timer);
      timer = 0;
      if (!showing || !deps.isPageVisible()) return;
      timer = deps.setTimeout(async () => { await load(); schedule(); }, REFRESH_MS);
    }

    async function start() {
      if (!showing || !deps.isPageVisible()) return;
      await load();
      schedule();
    }

    return {
      open() { showing = true; $("dash").hidden = false; return start(); },
      close() { showing = false; generation++; deps.clearTimeout(timer); timer = 0; $("dash").hidden = true; },
      // The page went hidden or came back: no polling while hidden, a fresh read on return.
      visibilityChanged() { if (!showing) return undefined; if (deps.isPageVisible()) return start(); deps.clearTimeout(timer); timer = 0; return undefined; },
      // The big button. The PC's `paused` message (setPaused) is what flips the view to "Tools stopped".
      stop() {
        if (paused) return;
        if (!deps.sendStopAll()) {
          $("dash-note").textContent = "Not connected to the PC. Try again.";
          return;
        }
        $("dash-note").textContent = "Stopping...";
      },
      // "Report a problem" (#2167): the PC saves the last 2 minutes of its log with this phone's events. Local only.
      async report() {
        if ($("dash-report").disabled) return false;  // one post at a time, so a double tap shows one answer
        $("dash-report").disabled = true;
        $("dash-note").textContent = "Saving a problem report...";
        try {
          const response = await deps.fetch("/api/report", { method: "POST", headers: { Authorization: `Bearer ${deps.getToken()}` } });
          const body = await response.json().catch(() => ({}));
          $("dash-note").textContent = typeof body.message === "string" ? body.message : "That didn't work. Try again.";
          return response.ok;
        } catch {
          $("dash-note").textContent = "Not connected to the PC. Try again.";
          return false;
        } finally {
          $("dash-report").disabled = false;
        }
      },
      setPaused(value) {
        paused = !!value;
        $("dash-note").textContent = "";
        showPaused();
      },
      isShowing: () => showing,
    };
  }

  root.ArvexDashboard = { create, ago, REFRESH_MS, PAUSED_TEXT };
})(typeof window !== "undefined" ? window : globalThis);
