/* The Quick actions' fixed values and lines (moved out of quick.js, #1783). Loaded before quick-views.js and
 * quick.js, which read them from window.ArvexQuickLines. */
"use strict";

(function (root) {
  const SHOT_MS = 60000;
  const DONE_MS = 3000;
  const NOTE_MS = 4000;
  const TASK_MAX = 300;
  const PAUSED_TEXT = "Tools stopped. Resume at the PC.";
  const TILES = [
    ["open_app", "Open app"], ["run_command", "Run command"], ["claude_job", "Claude Code job"],
    ["screenshot", "Screenshot"], ["lock", "Lock PC"],
  ];
  const LINES = {
    busy: "ARVEX is busy. Try again in a moment.",
    declined: "Declined at the PC.",
    timeout: "No answer at the PC, so nothing ran.",
    offline: "PC offline",
    expired: "Screenshot expired",
  };

  root.ArvexQuickLines = { SHOT_MS, DONE_MS, NOTE_MS, TASK_MAX, PAUSED_TEXT, TILES, LINES };
})(typeof window !== "undefined" ? window : globalThis);
