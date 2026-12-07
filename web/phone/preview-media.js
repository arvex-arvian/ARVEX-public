/* The Short preview's storyboard stills and video (moved out of preview.js, #1783). preview.js creates it with its
 * deps and a `page` that gives the open Short's id, data and busy flag, its el/clear/authed helpers and post().
 * The video and stills are fetched with the token in the header (never in a URL) and shown from blobs; the video
 * is muted and never autoplayed. */
"use strict";

(function (root) {
  const { LINES } = root.ArvexPreviewLines;

  /* deps: as preview.js; page: { id, data, busy (getters), el, clear, authed, post(path, body) } */
  function create(deps, page) {
    const $ = deps.byId;
    const { el, clear, authed } = page;
    let videoUrl = "";
    let stillUrls = [];
    let okButton = null;

    function dropStills() {
      for (const url of stillUrls) deps.revokeObjectURL(url);
      stillUrls = [];
    }

    async function loadStill(forId, n, img) {
      try {
        const response = await deps.fetch(`/api/shorts/${encodeURIComponent(forId)}/stills/${n}`, { headers: authed() });
        if (!response.ok) return;
        const blob = await response.blob();
        if (forId !== page.id) return;
        const url = deps.createObjectURL(blob);
        stillUrls.push(url);
        img.src = url;
        img.hidden = false;
      } catch (_err) {
        // the line and prompt still show without the still
      }
    }

    /* The free storyboard (#1064): shots in order, each with its still, line and Veo prompt, and the OK button,
     * which sends the fingerprint of what this page shows. No clip is made and no credit is spent by it. */
    function storyboard(forId) {
      const data = page.data;
      const box = $("pv-storyboard");
      clear(box);
      dropStills();
      okButton = null;
      const board = data && data.storyboard;
      box.hidden = !board;
      if (!board) return;
      for (const shot of board.shots || []) {
        const item = el("div", "pv-shot");
        const img = el("img", "pv-still");
        img.alt = `Shot ${Number(shot.n) || ""}`;
        img.hidden = true;
        item.appendChild(img);
        item.appendChild(el("p", "pv-line", `${Number(shot.n) || ""}. ${String(shot.line || "")}`));
        item.appendChild(el("p", "pv-prompt", String(shot.prompt || "")));
        box.appendChild(item);
        if (shot.still) loadStill(forId, Number(shot.n), img);
      }
      if (board.state !== "approved") {
        okButton = el("button", "pv-ask", LINES.boardOk);
        okButton.type = "button";
        okButton.disabled = page.busy;
        okButton.addEventListener("click", () => okBoard());
        box.appendChild(okButton);
      }
    }

    function okBoard() {
      const data = page.data;
      const board = data && data.storyboard;
      if (!board || typeof board.fingerprint !== "string") return null;
      return page.post("storyboard/ok", { fingerprint: board.fingerprint });
    }

    function dropVideo() {
      const video = $("pv-player");
      video.hidden = true;
      video.removeAttribute("src");
      if (videoUrl) deps.revokeObjectURL(videoUrl);
      videoUrl = "";
    }

    async function loadVideo(forId) {
      const data = page.data;
      dropVideo();
      $("pv-video-note").hidden = false;
      $("pv-video-note").textContent = data && data.video ? "Loading video…" : "Video not made yet";
      if (!data || !data.video) return;
      try {
        const response = await deps.fetch(`/api/shorts/${encodeURIComponent(forId)}/video`, { headers: authed() });
        if (!response.ok) throw new Error(String(response.status));
        const blob = await response.blob();
        if (forId !== page.id) return;  // closed or another Short opened meanwhile
        videoUrl = deps.createObjectURL(blob);
        const video = $("pv-player");
        video.muted = true;
        video.autoplay = false;
        video.src = videoUrl;
        video.hidden = false;
        $("pv-video-note").hidden = true;
      } catch (_err) {
        if (forId === page.id) $("pv-video-note").textContent = "The video didn't load.";
      }
    }

    return { dropStills, storyboard, okBoard, dropVideo, loadVideo, okButton: () => okButton };
  }

  root.ArvexPreviewMedia = { create };
})(typeof window !== "undefined" ? window : globalThis);
