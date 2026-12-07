"use strict";

function updateFresh() {
  if (!DATA) return;
  const age = (Date.now() - new Date(DATA.generated_at)) / 60000;
  const left = Math.max(0, Math.ceil((reloadAt - Date.now()) / 60000));
  $("fresh").textContent = `Updated ${ago(DATA.generated_at)}` + (liveRuns ? ` · live check ${melTime(new Date()).split(", ").pop()}` : "")
    + (window.OFFICE_SNAPSHOT ? " · saved copy" : ` · next refresh in ${left} min`);
  $("dot").classList.toggle("stale", age > 30);
}

// A refresh can swap the file while the page reads it; one more try a few seconds later nearly always works.
const RETRY_MS = 3000;
async function fetchJson(url, retry = true) {
  try {
    const r = await fetch(url + "?t=" + Date.now(), { cache: "no-store" });
    if (!r.ok) throw new Error(r.status);
    return await r.json();
  } catch (e) {
    if (!retry) throw e;
    await new Promise(done => setTimeout(done, RETRY_MS));
    return fetchJson(url, false);
  }
}

async function loadData() {
  // A saved copy (a preview page) sets its data in a script instead of data.json.
  if (window.OFFICE_SNAPSHOT) { DATA = window.OFFICE_SNAPSHOT; render(); return; }
  try {
    // Retry only while nothing has loaded yet; once there is data, the next 2-minute reload is the retry.
    DATA = await fetchJson("data.json", !DATA);
    render();
    loadHistory();
  } catch (e) {
    if (!DATA) $("plain").innerHTML = "<b>In plain words</b>Couldn't load the office data yet. It's made every 10 minutes; try Refresh in a minute.";
  }
}

// Straight from GitHub's public API (no login; GitHub allows 60 checks an hour per phone, this uses 40), so
// "who is working" moves between the 10-minute snapshots. If GitHub says no, keep the snapshot.
async function liveCheck() {
  if (!repo || document.hidden || web !== "https://github.com") return;
  try {
    const get = async status => {
      const r = await fetch(`https://api.github.com/repos/${repo}/actions/runs?status=${status}&per_page=100`, { headers: { Accept: "application/vnd.github+json" } });
      if (!r.ok) throw new Error(r.status);
      return (await r.json()).workflow_runs || [];
    };
    const [busy, queued] = await Promise.all([get("in_progress"), get("queued")]);
    liveRuns = busy.concat(queued);
    render();
  } catch (e) { liveRuns = null; }
}

function showTheme() {
  const dark = document.documentElement.dataset.theme === "dark";
  $("theme").textContent = dark ? "☀ Light" : "🌙 Night";
  $("theme").setAttribute("aria-label", dark ? "Switch to the light theme" : "Switch to the night theme");
}
$("theme").onclick = () => {
  const next = document.documentElement.dataset.theme === "dark" ? "light" : "dark";
  document.documentElement.dataset.theme = next;
  try { localStorage.setItem("arvex-theme", next); } catch (e) { /* private window: just this visit */ }
  showTheme();
};
showTheme();
$("q").addEventListener("input", () => { shown = 40; renderTickets(); });
$("moreBtn").onclick = () => { shown += 40; renderTickets(); };
$("refresh").onclick = async () => { await loadData(); await liveCheck(); };
document.addEventListener("visibilitychange", () => { if (!document.hidden) { loadData().then(liveCheck); } });
loadData().then(liveCheck);
setInterval(loadData, 2 * 60 * 1000);
setInterval(liveCheck, 3 * 60 * 1000);
setInterval(updateFresh, 30 * 1000);
// The whole page reloads every 10 minutes (when the new data lands), so a page left open on a
// phone also picks up any change to the page itself. A saved copy has nothing newer to load.
// Offline at that moment? Keep the last good view and try again in a minute.
async function reloadPage() {
  try {
    if (!navigator.onLine || !(await fetch("data.json?t=" + Date.now(), { cache: "no-store" })).ok) throw new Error("offline");
    location.reload();
  } catch (e) { setTimeout(reloadPage, 60 * 1000); }
}
if (!window.OFFICE_SNAPSHOT) setTimeout(reloadPage, reloadAt - Date.now());
let resizeTimer, lastWidth = innerWidth;
addEventListener("resize", () => {
  if (innerWidth === lastWidth) return;  // a phone's address bar showing or hiding is not a resize worth redrawing
  lastWidth = innerWidth;
  clearTimeout(resizeTimer); resizeTimer = setTimeout(() => { render(); renderTrends(); }, 200);
});
