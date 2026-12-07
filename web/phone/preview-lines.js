/* The Short preview's fixed values and lines (moved out of preview.js, #1783). Loaded before preview-view.js,
 * preview-media.js and preview.js, which read them from window.ArvexPreviewLines. */
"use strict";

(function (root) {
  const ID = /^\d{4}-\d{2}-\d{2}-[a-z0-9-]+$/;  // the same names as the PC makes (arvex/youtube/preview.py)
  const LETTERS = ["A", "B", "C"];
  const NOTE_MAX = 500;
  const GAP_MS = 2000;  // the server takes one pick or note every 2 s
  const LINES = {
    pick: "Pick A, B or C",
    picked: (letter) => `Picked ${letter} · not approved yet`,
    changes: "Changes asked · still a draft",
    paused: "Paused at the PC",
    saving: "Saving…",
    gone: "That Short isn't on the PC.",
    offline: "PC offline",
    busy: "One at a time, please.",
    board: { waiting: "Storyboard · waiting for your OK", approved: "Storyboard · approved",
             stale: "Storyboard · changed since your OK" },
    boardOk: "OK this storyboard",
    noLink: "upload the long video first",
  };

  /* The Short id in a link's hash ("#short=2026-10-28-tea"), or "". */
  function idFromHash(hash) {
    const match = /^#short=(.+)$/.exec(String(hash || ""));
    return match && ID.test(match[1]) ? match[1] : "";
  }

  root.ArvexPreviewLines = { ID, LETTERS, NOTE_MAX, GAP_MS, LINES, idFromHash };
})(typeof window !== "undefined" ? window : globalThis);
