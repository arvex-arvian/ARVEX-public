"use strict";

// CI triages done by plain rules or the local brain instead of Claude, from the revise jobs' logs (#2133). Only the
// count: the fix round still reads the log tail, so the Claude tokens these save are not known yet.
function localBrainTile(lb) {
  const t = lb && lb.kinds && lb.kinds["ci-triage"];
  const runs = t && Number.isFinite(t.runs) ? t.runs : 0, days = lb && Number.isFinite(lb.days) ? lb.days : 0;
  return runs ? [["CI triages without Claude", runs, `read before the fix round, last ${days} days`]] : [];
}

function render() {
  const d = DATA; if (!d) return;
  repo = /^[\w.-]+\/[\w.-]+$/.test(d.repo || "") ? d.repo : repo;
  web = /^https:\/\/[\w.-]+$/.test(d.web || "") ? d.web : web;
  const s = d.spend, st = d.stages || {};
  const all = currentWorkers();
  const working = all.filter(isRunning), waiting = all.length - working.length;
  const open = d.tickets.length;
  const overdue = d.tickets.filter(t => t.overdue);
  $("banner").innerHTML = (d.settings.paused ? `<div class="banner">⏸ The office is paused (the office-paused label is on). No new work starts until it's removed.</div>` : "") +
    (d.warnings || []).map(w => `<div class="banner">Some numbers may be low: ${esc(w)}</div>`).join("");
  // The weekly plan percent comes only from a measured reading; the dollars are the office's own estimate (#1411).
  const planPct = s.plan_used && Number.isFinite(s.plan_used.percent) ? Math.round(s.plan_used.percent) : null;
  $("plain").innerHTML = `<b>In plain words</b>${working.length} AI worker${working.length === 1 ? " is" : "s are"} working` +
    (waiting ? `, ${waiting} waiting for a free runner. ` : " right now. ") +
    `${open} tickets are open: ${st["In review"] || 0} in review, ${(st["Working now"] || 0) + (st["In progress"] || 0)} being built, ${st["Waiting"] || 0} waiting. ` +
    `${d.merged_today.length} PRs merged today. The office estimates about ${money(s.today)} of Claude today. ` +
    (planPct !== null ? `Weekly plan usage is ${planPct}%, checked ${esc(s.plan_used.checked || "")}.` : "Weekly plan usage is not checked.") +
    (overdue.length ? ` ${overdue.length} ticket${overdue.length === 1 ? " is" : "s are"} past the ETA.` : "") +
    (d.queue ? ` ${esc(d.queue)}.` : "");

  const tiles = [
    ["Working now", working.length, waiting ? `${waiting} waiting` : "AI workers busy"],
    ["Open tickets", open, `${st["Waiting"] || 0} waiting`],
    ["Open PRs", d.prs.length, `${d.prs.filter(p => p.state === "Waiting for review").length} waiting for review`],
    ["Merged today", d.merged_today.length, "PRs joined ARVEX"],
    ["Estimated today", money(s.today), `${money(s.last_5h)} in the last 5 h`],
    ["Estimated this week", money(s.since_reset), `since ${s.week_reset}`],
    ...(d.baseline ? [["GitHub baseline", `${d.baseline.prs_merged} / ${d.baseline.tickets_done}`, `PRs merged / tickets done, ${d.baseline.when}; about ${d.baseline.tickets_per_day} tickets a day ${d.baseline.per_day_when}. Today: ${d.merged_today.length} merged, ${(d.closed_by_day.at(-1) || {}).count || 0} done`]] : []),
    ...localBrainTile(d.local_brain),
  ];
  $("tiles").innerHTML = tiles.map(t => `<div class="tile"><div class="k">${t[0]}</div><div class="v">${t[1]}</div><div class="s">${esc(t[2])}</div></div>`).join("");

  renderWorkers(all);
  $("slowList").innerHTML = (d.slowdowns || []).map(r => `<li><span><b>${esc(r.role)}</b><br><span class="why">${esc(r.why)}</span></span><span class="w">${esc(SLOW_KIND[r.kind] || "")}</span></li>`).join("") || `<li class="empty">Nothing is slowing the office down right now.</li>`;
  renderTickets();

  // Usage gauge: rolling 7 days is what the office's budget breaker watches. All dollars, all estimates, never the plan meter.
  const budget = s.budget_week || 0, used = s.rolling_7d, stopAt = s.stop_at || 0.85;
  $("weekTitle").textContent = budget ? `Estimate: ${money(used)} of ${money(budget)} office budget (last 7 days)` : `Estimate: ${money(used)} in the last 7 days`;
  $("weekReset").textContent = `Plan week: about ${money(s.since_reset)} since ${s.week_reset} (estimate). Resets ${s.next_reset}.`;
  const share = budget ? Math.min(1, used / budget) : 0;
  const gColor = share >= stopAt ? "var(--crit)" : share >= stopAt * 0.75 ? "var(--warn)" : "var(--good)";
  $("gauge").innerHTML = budget ? `<div class="fill" style="width:${share * 100}%;background:${gColor}"></div><div class="stop" style="left:${stopAt * 100}%" title="Office pauses here"></div>` : "";
  $("gaugeLegend").innerHTML = budget ? `<span>$0</span><span style="color:var(--crit)">pauses at about ${money(budget * stopAt)}</span><span>${money(budget)}</span>` : "<span>No weekly budget set</span>";
  bars($("hourChart"), s.by_hour, [{ key: "usd", name: "Cost", color: "var(--s1)" }], { fmt: v => "$" + (+v).toFixed(v < 10 ? 2 : 0), label: r => r.hour, every: 3, min: 10 });
  // Days before the oldest kept cost record show as missing, not as $0.
  const firstDay = s.by_day.findIndex(r => r.usd > 0);
  bars($("dayChart"), firstDay > 0 ? s.by_day.slice(firstDay) : s.by_day, [{ key: "usd", name: "Cost", color: "var(--s1)" }], { fmt: v => "$" + Math.round(v), label: r => r.day, min: 10 });
  hbars($("groupChart"), Object.entries(s.by_group_24h).map(([k, v]) => ({ label: k, value: v, color: GROUP_COLOR[k] })), { fmt: money });
  hbars($("roleChart"), s.by_role_24h.map(r => ({ label: r.role, value: r.usd })), { fmt: money });

  $("epics").innerHTML = d.epics.map(e => {
    const p = e.total ? e.done / e.total : 0;
    return `<div class="epic"><div class="top"><a href="${esc(link(e.url))}" target="_blank" rel="noopener">${e.earning ? "💰 " : ""}${esc(e.title)}</a><span class="eta">${e.eta ? "ETA " + esc(e.eta) : ""}</span></div>
      <div class="bar-row" style="grid-template-columns:1fr auto" data-tip="${esc(`${e.track ? "" : `#${num(e.number)}\n`}${num(e.done)} of ${num(e.total)} tickets done`)}"><div class="track"><div class="fill" style="width:${Math.max(p ? 2 : 0, p * 100)}%;background:${e.earning ? "var(--s3)" : "var(--s1)"}"></div></div><span class="val">${num(e.done)}/${num(e.total)}</span></div></div>`;
  }).join("") || `<p class="empty">No open epics.</p>`;
  wireTips($("epics"));

  const prCounts = PR_STATES.map(([k, c]) => ({ label: k, color: c, value: d.prs.filter(p => p.state === k).length }));
  strip($("prBar"), $("prLegend"), prCounts);
  const hrs = h => h < 24 ? `${Math.round(h)} h old` : `${Math.round(h / 24)} days old`;
  $("prList").innerHTML = d.prs.map(p => `<li><span><a href="${esc(link(p.url))}" target="_blank" rel="noopener">#${num(p.number)}</a> ${esc(p.title)}<br><span class="pill" style="margin-top:3px"><i style="background:${(PR_STATES.find(x => x[0] === p.state) || [])[1]}"></i>${esc(p.state)}</span></span><span class="w">${hrs(p.age_hours)}</span></li>`).join("") || `<li class="empty">No open PRs.</li>`;

  const md = d.merged_by_day.map((r, i) => ({ label: r.day, merged: r.count, closed: (d.closed_by_day[i] || {}).count || 0 }));
  bars($("mergeChart"), md, [{ key: "merged", name: "PRs merged", color: "var(--s1)" }, { key: "closed", name: "Tickets closed", color: "var(--s2)" }], { label: r => r.label });
  $("mergedTodayTitle").textContent = `Merged today (${d.merged_today.length})`;
  $("mergedToday").innerHTML = d.merged_today.slice(0, 25).map(p => `<li><span><a href="${esc(link(p.url))}" target="_blank" rel="noopener">#${num(p.number)}</a> ${esc(p.title)}</span><span class="w">${esc(p.when.split(", ")[1] || p.when)}</span></li>`).join("") || `<li class="empty">Nothing merged yet today.</li>`;

  bars($("runChart"), d.jobs_by_hour, ["Building", "Checking", "Planning"].map(k => ({ key: k, name: k, color: GROUP_COLOR[k] })), { stacked: true, label: r => r.hour, every: 3 });

  $("failList").innerHTML = d.failures.map(f => `<li><span><a href="${esc(link(f.url))}" target="_blank" rel="noopener">${esc(f.title)}</a>${f.workflows.join() !== f.title ? `<br><span class="w">failed: ${esc(f.workflows.join(", "))}</span>` : ""}</span><span class="w">${esc(f.when.split(", ")[1] || f.when)}</span></li>`).join("") || `<li class="empty">No failures in the last 24 hours. 🎉</li>`;
  const stuck = d.tickets.filter(t => t.stage === "Failed" || t.stage === "Blocked" || t.overdue).slice(0, 25);
  $("stuckList").innerHTML = stuck.map(t => `<li><span><a href="${esc(link(t.url))}" target="_blank" rel="noopener">#${num(t.number)}</a> ${esc(t.title)}</span><span class="w">${t.overdue ? `<span class="late">late (${esc(t.eta_text)})</span>` : esc(t.stage)}</span></li>`).join("") || `<li class="empty">Nothing stuck.</li>`;

  if (repo) $("repoLinks").innerHTML = `<a href="${web}/${repo}/issues" target="_blank" rel="noopener">All tickets</a> · <a href="${web}/${repo}/pulls" target="_blank" rel="noopener">All PRs</a> · <a href="${web}/${repo}/actions" target="_blank" rel="noopener">All office jobs</a> · <a href="https://github.com/users/arvex-arvian/projects/1" target="_blank" rel="noopener">Board</a>`;
  updateFresh();
}

// Workers from the 10-minute snapshot, minus runs the live check says have finished,
// plus office runs the live check sees that the snapshot doesn't know yet.
function currentWorkers() {
  const snap = DATA.working_now || [];
  if (!liveRuns) return snap;
  const liveIds = new Set(liveRuns.map(r => r.id));
  const kept = snap.filter(w => liveIds.has(w.run));
  const known = new Set(snap.map(w => w.run));
  const fresh = liveRuns.filter(r => !known.has(r.id) && isOfficeRun(r)).map(r => {
    const m = /#(\d+)/.exec(r.display_title || r.name || "");
    return { role: friendlyRun(r.name), group: /Review|review/.test(r.name) ? "Checking" : "Building", ref: m ? +m[1] : null, run: r.id,
      title: r.display_title, url: r.html_url, status: r.status, minutes: Math.max(0, Math.round((Date.now() - new Date(r.run_started_at || r.created_at)) / 60000)), fresh: true };
  });
  return kept.concat(fresh);
}
// Only a job that is really running is "working"; queued, waiting and pending ones are waiting for a runner.
function isRunning(w) { return w.status === "in_progress"; }
function isOfficeRun(r) { return /^(Office|Review desk|PR review|Role on label|Claude on mention)/.test(r.name || ""); }
function friendlyRun(name) {
  if (/^Office #/.test(name)) return "Office team";
  if (/^Review desk/.test(name)) return "Review desk";
  return name.replace(/^Office /, "").replace(/^\w/, c => c.toUpperCase());
}

function renderWorkers(list) {
  const byTicket = Object.fromEntries(DATA.tickets.map(t => [t.number, t]));
  $("workers").innerHTML = list.map(w => {
    const t = w.ref && byTicket[w.ref];
    const who = t && t.dev && /Developer/.test(w.role) ? ` (${esc(t.dev)})` : "";
    const what = t ? `#${num(t.number)} ${esc(t.title)}` : w.ref ? `#${w.ref} ${esc(w.title)}` : esc(w.title);
    return `<a class="worker" href="${esc(link(w.url))}" target="_blank" rel="noopener"><span class="avatar" style="background:${GROUP_COLOR[w.group] || "var(--s1)"}">${esc(initials(w.role))}</span>
      <span><div class="r">${esc(w.role)}${who}</div><div class="t">${what}</div><div class="m">${isRunning(w) ? "busy for " + mins(w.minutes) : "waiting for a runner"}${w.fresh ? " · just started" : ""}</div></span></a>`;
  }).join("") || `<p class="empty">Nobody is working right now. The office starts new work every few minutes.</p>`;
  const robots = liveRuns ? liveRuns.filter(r => !list.some(w => w.run === r.id)).length : DATA.robots_running;
  $("robots").textContent = robots ? `Plus ${robots} robot step${robots === 1 ? "" : "s"} running (tests, merging, security scans). They cost nothing.` : "";
}

function renderTickets() {
  const d = DATA, st = d.stages || {};
  strip($("stageBar"), $("stageLegend"), STAGES.map(([k, c, note]) => ({ label: k, color: c, value: st[k] || 0, note })));
  // A stage that emptied since the last reload drops back to All.
  if (filter !== "All" && !(filter === "Late" ? d.tickets.some(t => t.overdue) : st[filter])) filter = "All";
  const chips = ["All", ...STAGES.map(s => s[0]).filter(k => st[k]), "Late"];
  $("stageChips").innerHTML = chips.map(c => `<button class="chip" type="button" aria-pressed="${c === filter}" data-f="${c}">${c}${c === "All" ? ` ${d.tickets.length}` : c === "Late" ? ` ${d.tickets.filter(t => t.overdue).length}` : ` ${st[c]}`}</button>`).join("");
  $("stageChips").querySelectorAll(".chip").forEach(b => b.onclick = () => { filter = b.dataset.f; shown = 40; renderTickets(); });
  const q = $("q").value.trim().toLowerCase().replace(/^#/, "");
  let list = d.tickets.filter(t => filter === "All" || (filter === "Late" ? t.overdue : t.stage === filter));
  if (q) list = list.filter(t => `${t.number} ${t.title} ${t.dev} ${t.owner} ${t.working.join(" ")} ${t.kind}`.toLowerCase().includes(q));
  $("ticketList").innerHTML = list.slice(0, shown).map(t => {
    const who = t.working.length ? `${t.working.join(", ")} working now` : t.dev ? `Developer ${t.dev}` : t.owner ? t.owner : "Not picked up yet";
    const eta = t.eta_text ? `<span class="${t.overdue ? "late" : ""}"><b>ETA</b> ${esc(t.eta_text)}${t.eta && !/^\d{4}-/.test(t.eta_text) ? ` (by ${esc(t.eta)})` : ""}${t.overdue ? " · late" : ""}</span>` : `<span><b>ETA</b> not set</span>`;
    return `<div class="ticket"><div class="title"><a href="${esc(link(t.url))}" target="_blank" rel="noopener"><span class="n">#${num(t.number)}</span> ${esc(t.title)}</a>${t.priority ? " ⭐" : ""}</div>
      <span class="pill"><i style="background:${STAGE_COLOR[t.stage]}"></i>${esc(t.stage)}</span>
      <div class="meta"><span><b>Who</b> ${esc(who)}</span>${eta}${t.pr ? `<span><b>PR</b> <a href="${web}/${repo}/pull/${num(t.pr)}" target="_blank" rel="noopener">#${num(t.pr)}</a></span>` : ""}<span><b>${esc(t.kind)}</b> · opened ${t.age_days < 1 ? "today" : Math.round(t.age_days) + " d ago"}</span></div></div>`;
  }).join("") || `<p class="empty">No tickets match.</p>`;
  $("moreBtn").hidden = list.length <= shown;
  $("moreBtn").textContent = `Show more (${list.length - shown} left)`;
}
