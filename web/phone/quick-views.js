/* The Quick actions' pickers and screenshot view (moved out of quick.js, #1783). quick.js creates it with its deps
 * and a `page` that gives the PC's lists and the chosen project, its el helper and grid/send/note/setDisabled.
 * The pickers list only what GET /api/quick returns. Everything from the PC is set with textContent.
 * A screenshot stays in memory for 60 s, then the image is removed; there is no save or share button. */
"use strict";

(function (root) {
  const { SHOT_MS, NOTE_MS, TASK_MAX, LINES } = root.ArvexQuickLines;

  /* deps: as quick.js; page: { options, project (getters), el, grid, send, note, setDisabled } */
  function create(deps, page) {
    const $ = deps.byId;
    const { el, grid, send, note, setDisabled } = page;
    let shotUrl = "";
    let shotTimer = 0;

    function back() {
      const button = el("button", "chip quick-back", "Back");
      button.type = "button";
      button.addEventListener("click", grid);
      return button;
    }

    function list(rows, hint) {
      const body = $("quick-body");
      body.replaceChildren(back());
      body.dataset.view = "list";
      if (hint) body.append(el("p", "quick-hint", hint));
      const ul = el("ul", "quick-list");
      if (!rows.length) ul.append(el("li", "empty", "Nothing on the PC's list yet."));
      for (const [label, onPick] of rows) {
        const li = el("li");
        const button = el("button", "quick-row", label);
        button.type = "button";
        button.addEventListener("click", onPick);
        li.append(button);
        ul.append(li);
      }
      body.append(ul);
      setDisabled();
      return body;
    }

    function appPicker() {
      const body = list(page.options.apps.map((name) => [name, () => send({ kind: "open_app", app: name })]));
      const filter = el("input", "quick-filter");
      filter.type = "search";
      filter.placeholder = "Find an app";
      filter.setAttribute("aria-label", "Find an app");
      filter.addEventListener("input", () => {
        const q = filter.value.trim().toLowerCase();
        for (const li of body.querySelectorAll(".quick-list li")) li.hidden = q !== "" && !li.textContent.toLowerCase().includes(q);
      });
      body.insertBefore(filter, body.querySelector(".quick-list"));
    }

    function taskBox() {
      const body = $("quick-body");
      body.replaceChildren(back());
      body.dataset.view = "task";
      body.append(el("p", "quick-hint", `Claude Code in ${page.project}`));
      const box = el("textarea", "quick-task");
      box.maxLength = TASK_MAX;
      box.setAttribute("aria-label", "What should Claude Code do?");
      const count = el("p", "quick-count", `0/${TASK_MAX}`);
      box.addEventListener("input", () => {
        count.textContent = `${box.value.length}/${TASK_MAX}`;
        count.classList.toggle("near", box.value.length >= TASK_MAX - 20);
      });
      const ask = el("button", "quick-ask", "Ask at the PC");
      ask.type = "button";
      ask.addEventListener("click", () => {
        const task = box.value.trim();
        if (task) send({ kind: "claude_job", project: page.project, task });
      });
      body.append(box, count, ask, el("p", "quick-hint", "The PC reads this back and waits for a yes."));
      setDisabled();
    }

    async function fetchShot(id) {
      dropShot();
      try {
        const response = await deps.fetch(`/api/quick/shot/${encodeURIComponent(id)}`, {
          headers: { Authorization: `Bearer ${deps.getToken()}` }, cache: "no-store",
        });
        if (!response.ok) { note(LINES.expired, "note"); return; }
        shotUrl = deps.createObjectURL(await response.blob());
      } catch {
        note(LINES.offline, "refused");
        return;
      }
      const body = $("quick-body");
      body.replaceChildren(back());
      body.dataset.view = "shot";
      const img = el("img", "quick-shot");
      img.alt = "Your PC screen";
      img.src = shotUrl;
      img.addEventListener("click", () => img.classList.toggle("full"));
      const bar = el("div", "quick-expiry");
      body.append(img, bar);
      shotTimer = deps.setTimeout(() => { dropShot(); grid(); note(LINES.expired, "note", NOTE_MS); }, SHOT_MS);
    }

    function dropShot() {
      deps.clearTimeout(shotTimer);
      shotTimer = 0;
      if (shotUrl) {
        for (const img of $("quick-body").querySelectorAll("img")) img.src = "";
        deps.revokeObjectURL(shotUrl);
        shotUrl = "";
      }
    }

    return { list, appPicker, taskBox, fetchShot, dropShot };
  }

  root.ArvexQuickViews = { create };
})(typeof window !== "undefined" ? window : globalThis);
