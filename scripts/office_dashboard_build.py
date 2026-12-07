"""build(): the dashboard's data.json from what the refresh read, and slowdowns(), what slows each role down (#1711).
Moved out of scripts/office_dashboard.py, which re-exports every name here."""

from __future__ import annotations

from collections import Counter
from datetime import datetime

from office_dashboard_base import LIVE, day_start, mel, when
from office_dashboard_board import closed_recent, open_prs, tickets, working_now
from office_dashboard_charts import earning_tracks, epics, failures, jobs_by_hour, per_day
from office_dashboard_spend import spend

SLOW_RUN_MINUTES = 30  # a role busy this long on one run is a slow run
REVIEW_WAIT_HOURS = 2.0  # a PR waiting this long for review slows the reviewers' queue
MAX_SLOW_ROWS = 20


def slowdowns(*, live: list[dict], runs: list[dict], prs: list[dict], board: list[dict], money: dict,
              paused: bool) -> list[dict]:
    """What is slowing each AI employee down right now, and why, most office-wide first.

    Each row is {"role", "why", "kind"}; kind is one of paused, usage, queue, slow-run, review, conflict,
    blocked, failed. Read only from what build() already has, so it costs no extra calls."""
    rows: list[dict] = []
    if paused:
        rows.append({"role": "Whole office", "kind": "paused",
                     "why": "The office is paused (the office-paused label is on), so no new work starts."})
    budget, used, stop_at = money.get("budget_week") or 0, money.get("since_reset") or 0, money.get("stop_at") or 0.85
    if budget and used >= budget * stop_at * 0.75:
        rows.append({"role": "Whole office", "kind": "usage",
                     "why": f"Usage limit: about ${used:.0f} of the ${budget:g} weekly budget is used (an estimate, "
                            f"not your plan usage), and the office pauses at about ${budget * stop_at:.0f}."})
    queued_robots = sum(1 for r in runs if r.get("status") in ("queued", "waiting", "pending", "requested"))
    for w in live:
        ref = f" on #{w['ref']}" if w.get("ref") else ""
        if w.get("status") != "in_progress":
            rows.append({"role": w["role"], "kind": "queue",
                         "why": f"Waiting for a free test runner{ref}: the laptop's CI queue is full "
                                f"({queued_robots} job{'s' if queued_robots != 1 else ''} waiting)."})
        elif w["minutes"] >= SLOW_RUN_MINUTES:
            rows.append({"role": w["role"], "kind": "slow-run",
                         "why": f"Slow run: busy for {w['minutes']} min{ref} "
                                "(a big change, slow tests or a busy laptop)."})
    waiting = [p for p in prs if p["state"] == "Waiting for review" and p["age_hours"] >= REVIEW_WAIT_HOURS]
    if waiting:
        oldest = max(p["age_hours"] for p in waiting)
        rows.append({"role": "Approver", "kind": "review",
                     "why": f"{len(waiting)} PR{'s' if len(waiting) != 1 else ''} waiting for review, the oldest "
                            f"{round(oldest)} h: builders wait on the review queue."})
    for p in prs:
        if p["state"] == "Merge conflict":
            rows.append({"role": "Developer", "kind": "conflict",
                         "why": f"#{p['number']} has a merge conflict with main, so it can't merge until it's fixed."})
    for t in board:
        who = t.get("owner") or "Developer"
        if t["stage"] == "Blocked":
            rows.append({"role": who, "kind": "blocked",
                         "why": f"#{t['number']} is blocked: it needs an answer or another ticket first."})
        elif t["stage"] == "Failed":
            rows.append({"role": who, "kind": "failed",
                         "why": f"#{t['number']}: the last run failed, so it waits for a retry."})
    return rows[:MAX_SLOW_ROWS]


def build(*, issues: list[dict], prs: list[dict], closed_prs: list[dict], closed_issues: list[dict],
          runs: list[dict], failed: list[dict], jobs: dict[int, list[dict]], artifacts: list[dict], settings: dict,
          now: datetime, earning_closed: list[dict] | None = None) -> dict:
    """earning_closed: on Gitea, every closed earning ticket, so the tracks count from the earning label (#856)."""
    live = working_now(runs, jobs, now)
    titles = {p["number"]: p["title"] for p in prs}
    for w in live:
        w["title"] = titles.get(w["ref"], w["title"])  # the PR's own title, not the push that started the run
    board = tickets(issues, prs, live, now)
    merged = [p for p in closed_prs if p.get("merged_at")]
    merged_today = [p for p in merged if when(p["merged_at"]) >= day_start(now)]
    closed = [t for i in closed_issues if "pull_request" not in i and (t := when(i.get("closed_at")))]
    paused = any("office-paused" in {lb["name"] for lb in i.get("labels") or []} for i in issues)
    open_list = open_prs(prs, now)
    money = spend(artifacts, now, settings)
    return {
        "generated_at": now.isoformat(), "generated": mel(now), "repo": settings.get("repo", ""),
        "settings": {**settings, "paused": paused},
        "working_now": live,
        "busy_count": sum(1 for w in live if w.get("status") == "in_progress"),
        "queued_count": sum(1 for w in live if w.get("status") != "in_progress"),
        "robots_running": sum(1 for r in runs if r.get("status") in LIVE and r["id"] not in {w["run"] for w in live}),
        "tickets": board, "stages": dict(Counter(t["stage"] for t in board)),
        "prs": open_list,
        "slowdowns": slowdowns(live=live, runs=runs, prs=open_list, board=board, money=money, paused=paused),
        "merged_today": [{"number": p["number"], "title": p["title"], "url": p["html_url"],
                          "when": mel(when(p["merged_at"]))} for p in sorted(merged_today, key=lambda p: p["merged_at"],
                                                                             reverse=True)],
        "merged_by_day": per_day([when(p["merged_at"]) for p in merged], now),
        "closed_by_day": per_day(closed, now),
        "closed_recent": closed_recent(closed_issues, now),
        "jobs_by_hour": jobs_by_hour(artifacts, now),
        "failures": failures(failed),
        "epics": (epics(issues, now) if earning_closed is None else
                  earning_tracks(issues, earning_closed, now, settings.get("web", ""), settings.get("repo", ""))
                  + [e for e in epics(issues, now) if not e["earning"]]),
        "spend": money,
    }
