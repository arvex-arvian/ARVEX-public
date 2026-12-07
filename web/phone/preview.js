/* The iPhone app's Short preview (issue #1052), opened from the "Short ready" push link `#short=<id>`.
 * It shows the three openings A, B and C, the script, captions, credits, the AI label and the video, and lets
 * Dilshan pick one or send a change note. Picking is not approving: approval stays at the PC ("review the
 * Short"), so this page has no approve button. A storyboard Short (#1064) shows its shots instead of options, with
 * one "OK this storyboard" button: that OK only lets the later clip step start, never an upload.
 * The video is fetched with the token in the header (never in a URL) and played from a blob, muted, never
 * autoplayed. Everything from the PC is set with textContent.
 * Split into parts (#1783), loaded before this file: preview-lines.js (ids and lines), preview-view.js (script,
 * captions, credits, pinned comment) and preview-media.js (storyboard stills and video). */
"use strict";

(function (root) {
  const { ID, LETTERS, NOTE_MAX, GAP_MS, LINES, idFromHash } = root.ArvexPreviewLines;

  /* deps: byId, createElement, fetch, getToken, setTimeout, createObjectURL(blob), revokeObjectURL(url) */
  function create(deps) {
    const $ = deps.byId;
    let id = "";
    let data = null;
    let busy = false;
    const page = {
      get id() { return id; }, get data() { return data; }, get busy() { return busy; }, el, clear, authed, post,
    };
    const { sections, fullVideo, pinned } = root.ArvexPreviewView.create(deps, page);
    const media = root.ArvexPreviewMedia.create(deps, page);
    const { dropStills, storyboard, okBoard, dropVideo, loadVideo } = media;

    function el(tag, className, text) {
      const node = deps.createElement(tag);
      if (className) node.className = className;
      if (text !== undefined) node.textContent = text;
      return node;
    }

    function clear(node) {
      while (node.firstChild) node.removeChild(node.firstChild);
    }

    function strip(text, state) {
      $("pv-strip").textContent = text;
      $("pv-strip").dataset.state = state || "";
    }

    function authed(extra) {
      return { Authorization: `Bearer ${deps.getToken()}`, ...(extra || {}) };
    }

    function status() {
      if (!data) return;
      const board = data.storyboard;
      if (board && !data.options) strip(LINES.board[board.state] || LINES.board.waiting,
                                        board.state === "approved" ? "done" : "waiting");
      else if (data.choice) strip(LINES.picked(data.choice), "done");
      else if (data.changes) strip(LINES.changes, "note");
      else strip(LINES.pick, "waiting");
    }

    function tiles() {
      const box = $("pv-options");
      clear(box);
      if (media.okButton()) media.okButton().disabled = busy;
      const options = data && data.options;
      if (!options && data && data.storyboard) return;  // a storyboard Short is one version, with nothing to pick
      if (!options) {
        box.appendChild(el("p", "pv-empty", "This Short has no options to pick from."));
        return;
      }
      for (const letter of LETTERS) {
        const option = options[letter] || {};
        const button = el("button", "pv-tile");
        button.type = "button";
        button.setAttribute("aria-pressed", data.choice === letter ? "true" : "false");
        if (data.choice && data.choice !== letter) button.classList.add("pv-dim");
        button.disabled = busy;
        button.appendChild(el("span", "pv-letter", letter));
        const words = el("span", "pv-words");
        words.appendChild(el("span", "pv-title", String(option.title || "")));
        words.appendChild(el("span", "pv-hook", String(option.hook || "")));
        button.appendChild(words);
        button.addEventListener("click", () => pick(letter));
        box.appendChild(button);
      }
    }

    async function load(withVideo) {
      const forId = id;
      try {
        const response = await deps.fetch(`/api/shorts/${encodeURIComponent(forId)}`, { headers: authed() });
        if (forId !== id) return;
        if (!response.ok) {
          data = null;
          tiles();
          fullVideo();
          pinned();
          storyboard(forId);
          strip(response.status === 404 ? LINES.gone : LINES.offline, "refused");
          return;
        }
        data = await response.json();
      } catch (_err) {
        if (forId === id) strip(LINES.offline, "refused");
        return;
      }
      tiles();
      sections();
      fullVideo();
      pinned();
      storyboard(forId);
      status();
      if (withVideo) loadVideo(forId);
    }

    async function post(path, body) {
      if (busy || !id) return null;
      busy = true;
      tiles();
      strip(LINES.saving, "sending");
      deps.setTimeout(() => { busy = false; tiles(); }, GAP_MS);
      try {
        const response = await deps.fetch(`/api/shorts/${encodeURIComponent(id)}/${path}`, {
          method: "POST", headers: authed({ "Content-Type": "application/json" }), body: JSON.stringify(body),
        });
        const answer = await response.json().catch(() => ({}));
        await load(false);  // what the PC holds now, also after a refusal
        if (response.status === 409 && answer.error === "Paused at the PC.") strip(LINES.paused, "paused");
        else if (response.status === 429) strip(LINES.busy, "note");
        else if (!response.ok || !answer.ok) strip(String(answer.error || LINES.offline), "refused");
        else $("pv-note-said").textContent = String(answer.said || "");
        return answer;
      } catch (_err) {
        strip(LINES.offline, "refused");
        return null;
      }
    }

    function pick(letter) {
      if (LETTERS.includes(letter)) return post("choice", { choice: letter });
      return null;
    }

    async function sendNote() {
      const note = $("pv-note").value.trim();
      if (!note || note.length > NOTE_MAX) return null;
      const answer = await post("changes", { note });
      if (answer && answer.ok) {
        $("pv-note").value = "";
        count();
        $("pv-note-form").hidden = true;
      }
      return answer;
    }

    function count() {
      const used = $("pv-note").value.length;
      $("pv-count").textContent = `${used}/${NOTE_MAX}`;
      $("pv-count").classList.toggle("near", used > NOTE_MAX - 50);
    }

    function open(shortId) {
      if (!ID.test(String(shortId || ""))) return false;
      id = shortId;
      data = null;
      $("pv-note-said").textContent = "";
      $("pv-note-form").hidden = true;
      $("preview").hidden = false;
      strip("", "");
      load(true);
      return true;
    }

    function close() {
      id = "";
      data = null;
      dropVideo();
      dropStills();
      $("preview").hidden = true;
    }

    $("pv-ask").addEventListener("click", () => { $("pv-note-form").hidden = false; });
    $("pv-note").addEventListener("input", count);
    $("pv-note-form").addEventListener("submit", (e) => { e.preventDefault(); sendNote(); });

    return { open, close, pick, sendNote, okBoard, isOpen: () => !!id };
  }

  root.ArvexPreview = { create, idFromHash };
})(typeof window !== "undefined" ? window : globalThis);
