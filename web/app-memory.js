/* The memory page (and its daily log tab), for app.js (moved out of app.js, #1780). */
(function () {
"use strict";

function create({ $, send, showError, gatePanel }) {
  // ---- memory page --------------------------------------------------------------
  // Fact text comes from the local HTTP API (never the WebSocket) and is shown with textContent only.
  // The page closes by itself after a minute, so personal notes are not left on screen.
  const MEMORY_AUTOCLOSE_MS = 60_000;
  const memoryPanel = $("memory-panel");
  let memoryTimer = 0;
  let memoryReturnFocus = null;

  async function loadMemories() {
    const list = $("memory-list");
    try {
      const res = await fetch("/api/memories", { cache: "no-store" });
      if (!res.ok) throw new Error(String(res.status));
      const { facts } = await res.json();
      list.replaceChildren();
      $("memory-empty").hidden = facts.length > 0;
      for (const fact of facts) {
        const item = document.createElement("li");
        const text = document.createElement("span");
        text.textContent = fact.text;
        const del = document.createElement("button");
        del.type = "button";
        del.className = "memory-btn danger";
        del.textContent = "Delete";
        del.setAttribute("aria-label", `Delete: ${fact.text}`);
        del.addEventListener("click", () => deleteMemory(fact.id));
        item.append(text, del);
        list.append(item);
      }
    } catch (err) {
      showError("I couldn't load my notes.");
    }
  }

  async function deleteMemory(id) {
    try {
      const res = await fetch(`/api/memories/${encodeURIComponent(id)}`, {
        method: "DELETE",
        headers: { "X-ARVEX": "1" },
      });
      if (!res.ok) throw new Error(String(res.status));
    } catch (err) {
      showError("I couldn't delete that.");
    }
    loadMemories();
  }

  // The daily log tab (#1120): the last search ARVEX ran, from /api/daylog/last. No delete buttons: by voice only.
  async function loadDaylog() {
    const list = $("daylog-list");
    try {
      const res = await fetch("/api/daylog/last", { cache: "no-store" });
      if (!res.ok) throw new Error(String(res.status));
      const { entries } = await res.json();
      list.replaceChildren();
      $("daylog-empty").hidden = entries.length > 0;
      for (const entry of entries) {
        const item = document.createElement("li");
        const when = document.createElement("span");
        when.className = "daylog-when";
        const at = new Date(entry.at);
        when.textContent = isNaN(at) ? String(entry.at) : at.toLocaleString([], {
          weekday: "short", day: "numeric", month: "short", hour: "numeric", minute: "2-digit" });
        const said = document.createElement("span");
        said.textContent = entry.user_text;
        const reply = document.createElement("span");
        reply.textContent = entry.reply_text;
        item.append(when, said, reply);
        list.append(item);
      }
    } catch (err) {
      showError("I couldn't load the daily log.");
    }
  }

  function showMemoryView(view) {
    const log = view === "log";
    $("memory-facts-view").hidden = log;
    $("memory-log-view").hidden = !log;
    $("memory-tab-facts").setAttribute("aria-pressed", String(!log));
    $("memory-tab-log").setAttribute("aria-pressed", String(log));
    if (log) loadDaylog();
    else loadMemories();
  }

  function setMemoryPanel(open, byHand, view = "facts") {
    if (open && !memoryPanel.hidden) {  // already open: switch to the asked-for tab and start the minute again
      showMemoryView(view);
      clearTimeout(memoryTimer);
      memoryTimer = setTimeout(() => setMemoryPanel(false, true), MEMORY_AUTOCLOSE_MS);
      return;
    }
    if (open === !memoryPanel.hidden) return;
    clearTimeout(memoryTimer);
    memoryPanel.hidden = !open;
    if (open) {
      gatePanel.hide(false);  // the backend counts the memory page as replacing it
      memoryReturnFocus = document.activeElement;
      showMemoryView(view);
      $("memory-close").focus();
      memoryTimer = setTimeout(() => setMemoryPanel(false, true), MEMORY_AUTOCLOSE_MS);
    } else {
      $("memory-list").replaceChildren();  // no personal text left in the page
      $("daylog-list").replaceChildren();
      if (memoryReturnFocus && memoryReturnFocus.focus) memoryReturnFocus.focus();
    }
    // So "close that" knows where things stand; a log search opens the page from a skill, so it is told too.
    if (byHand || (open && view === "log")) send({ type: "panel", name: "memory", open });
  }

  $("memory-close").addEventListener("click", () => setMemoryPanel(false, true));
  $("memory-tab-facts").addEventListener("click", () => showMemoryView("facts"));
  $("memory-tab-log").addEventListener("click", () => showMemoryView("log"));

  return { setMemoryPanel, memoryPanel };
}

(window.ArvexApp = window.ArvexApp || {}).memory = { create };
})();
