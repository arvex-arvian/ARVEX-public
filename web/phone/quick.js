/* The iPhone app's Quick actions (issue #115): open an app, run a command, ask for a Claude Code job,
 * take a screenshot or lock the PC, one tap each.
 * The phone only asks. The PC runs each one through the same gate as saying it, and a job that needs a yes
 * waits for that yes AT THE PC: this page shows "Waiting for a yes at the PC" and can never approve.
 * The pickers list only what GET /api/quick returns. Everything from the PC is set with textContent.
 * A screenshot stays in memory for 60 s, then the image is removed; there is no save or share button.
 * Split into parts (#1783), loaded before this file: quick-lines.js (fixed values and lines) and quick-views.js
 * (the pickers, the task box and the screenshot). */
"use strict";

(function (root) {
  const { SHOT_MS, DONE_MS, NOTE_MS, PAUSED_TEXT, TILES, LINES } = root.ArvexQuickLines;

  /* deps: byId, createElement, fetch, getToken, now(), setTimeout, clearTimeout, setInterval, clearInterval,
   *       createObjectURL(blob), revokeObjectURL(url) */
  function create(deps) {
    const $ = deps.byId;
    let showing = false;
    let options = { apps: [], commands: [], projects: [] };
    let paused = false;
    let inFlight = null;       // the kind being sent, or null
    let project = "";
    let noteTimer = 0;
    let countdown = 0;
    const page = { get options() { return options; }, get project() { return project; }, el, grid, send, note, setDisabled };
    const { list, appPicker, taskBox, fetchShot, dropShot } = root.ArvexQuickViews.create(deps, page);

    function el(tag, className, text) {
      const node = deps.createElement(tag);
      if (className) node.className = className;
      if (text !== undefined) node.textContent = text;
      return node;
    }

    function strip(text, state) {
      deps.clearTimeout(noteTimer);
      $("quick-strip").textContent = text;
      $("quick-strip").dataset.state = state || "";
    }

    function note(text, state, ms) {
      strip(text, state);
      if (ms) noteTimer = deps.setTimeout(() => { if (!inFlight) { strip(paused ? PAUSED_TEXT : "", paused ? "paused" : ""); grid(); } }, ms);
    }

    function setDisabled() {
      for (const button of $("quick-body").querySelectorAll("button")) button.disabled = paused || !!inFlight;
    }

    function grid() {
      project = "";
      const body = $("quick-body");
      body.replaceChildren();
      body.dataset.view = "grid";
      for (const [kind, label] of TILES) {
        const tile = el("button", `quick-tile quick-${kind}`, label);
        tile.type = "button";
        tile.dataset.kind = kind;
        tile.addEventListener("click", () => tap(kind));
        body.append(tile);
      }
      setDisabled();
    }

    function tap(kind) {
      if (paused || inFlight) return;
      if (kind === "open_app") appPicker();
      else if (kind === "run_command") {
        list(options.commands.map((c) => [String(c.label), () => send({ kind: "run_command", command: c.id })]),
          "Runs in the ARVEX home folder");
      } else if (kind === "claude_job") {
        list(options.projects.map((p) => [p, () => { project = p; taskBox(); }]));
      } else send({ kind });
    }

    async function loadOptions() {
      try {
        const response = await deps.fetch("/api/quick", { headers: { Authorization: `Bearer ${deps.getToken()}` }, cache: "no-store" });
        if (!response.ok) { note(response.status === 401 ? "Pair this phone again" : LINES.offline, "refused"); return; }
        const data = await response.json();
        options = { apps: data.apps || [], commands: data.commands || [], projects: data.projects || [] };
        setPaused(!!data.paused);
      } catch {
        note(LINES.offline, "refused");
      }
    }

    async function send(body) {
      if (paused || inFlight) return;
      inFlight = body.kind;
      setDisabled();
      strip("Sending...", "sending");
      let reply = null;
      try {
        const response = await deps.fetch("/api/quick", {
          method: "POST", cache: "no-store",
          headers: { Authorization: `Bearer ${deps.getToken()}`, "Content-Type": "application/json" },
          body: JSON.stringify(body),
        });
        if (response.status === 409) reply = { status: "busy", message: LINES.busy };
        else if (response.status === 401) reply = { status: "refused", message: "Pair this phone again" };
        else if (!response.ok) reply = { status: "refused", message: "That isn't one of the quick actions." };
        else reply = await response.json();
      } catch {
        reply = { status: "offline", message: LINES.offline };
      } finally {
        inFlight = null;
        stopCountdown();
      }
      show(reply);
    }

    async function show(reply) {
      const status = String(reply.status || "refused");
      const message = String(reply.message || "");
      if (status === "paused") { setPaused(true); return; }
      if (status === "done" && reply.shot) { await fetchShot(String(reply.shot)); return note(message, "done"); }
      if (status === "done") { grid(); return note(message, "done", DONE_MS); }
      if (status === "declined" || status === "timeout") { grid(); return note(LINES[status], "note", NOTE_MS); }
      if (status === "busy") { setDisabled(); return note(LINES.busy, "note", DONE_MS); }
      setDisabled();
      return note(message, "refused");
    }

    function stopCountdown() {
      deps.clearInterval(countdown);
      countdown = 0;
      $("quick-sheet").classList.remove("waiting");
    }

    function setPaused(value) {
      paused = !!value;
      if (paused) dropShot();
      if (showing) {
        if (paused) { grid(); strip(PAUSED_TEXT, "paused"); } else if ($("quick-strip").dataset.state === "paused") strip("", "");
        setDisabled();
      }
    }

    return {
      open() { showing = true; $("quick-sheet").hidden = false; grid(); strip(paused ? PAUSED_TEXT : "", paused ? "paused" : ""); return loadOptions(); },
      close() { showing = false; dropShot(); stopCountdown(); $("quick-sheet").hidden = true; },
      toggle(open) { return open ? this.open() : this.close(); },
      // The PC asks for a yes: only a job this phone sent counts; a question from a voice turn is ignored here.
      confirm(msg) {
        if (inFlight !== "claude_job") return;
        let left = Math.max(0, Math.round(Number(msg.seconds) || 10));
        $("quick-sheet").classList.add("waiting");
        strip(`Waiting for a yes at the PC · ${left} s`, "waiting");
        deps.clearInterval(countdown);
        countdown = deps.setInterval(() => {
          left = Math.max(0, left - 1);
          strip(`Waiting for a yes at the PC · ${left} s`, "waiting");
        }, 1000);
      },
      confirmDone() { stopCountdown(); },
      setPaused,
      isShowing: () => showing,
      isWaiting: () => countdown !== 0,
    };
  }

  root.ArvexQuick = { create, SHOT_MS, PAUSED_TEXT, TILES };
})(typeof window !== "undefined" ? window : globalThis);
