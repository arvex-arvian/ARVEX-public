"""The office dashboard's board (#1711): who works on what now, each ticket's stage, the Done column and the open PRs.
Moved out of scripts/office_dashboard.py, which re-exports every name here."""

from __future__ import annotations

from datetime import datetime, timedelta

from office_dashboard_base import (
    _CLOSES,
    _HASH,
    _JOB_PR,
    LIVE,
    MELBOURNE,
    day_label,
    mel,
    nice,
    parse_eta,
    role_of,
    when,
)


def linked(body: str) -> set[int]:
    return {int(n) for n in _CLOSES.findall(body or "")}


def working_now(runs: list[dict], jobs: dict[int, list[dict]], now: datetime) -> list[dict]:
    """Every Claude job running right now: the role, and the ticket or PR it works on."""
    out = []
    for run in runs:
        if run.get("status") not in LIVE:
            continue
        title = run.get("display_title") or run.get("name") or ""
        ref = _HASH.search(title) or _HASH.search(run.get("name") or "")
        for job in jobs.get(run["id"], []):
            role = role_of(job.get("name", ""))
            if not role or job.get("status") not in LIVE:
                continue
            started = when(job.get("started_at")) or when(run.get("created_at")) or now
            # A run's title is the push that started it; the job's own PR says what it really works on.
            target = _JOB_PR.search(job.get("name", "")) or ref
            out.append({"role": role[0], "group": role[1], "ref": int(target.group(1)) if target else None,
                        "run": run["id"], "workflow": run.get("name", ""), "title": title,
                        "url": job.get("html_url") or run.get("html_url"),
                        "status": job.get("status"), "minutes": max(0, int((now - started).total_seconds() // 60))})
    return sorted(out, key=lambda w: -w["minutes"])


def stage_of(labels: set[str], live: bool, has_pr: bool) -> str:
    if live:
        return "Working now"
    if "office-failed" in labels:
        return "Failed"
    if "needs-info" in labels or "blocked" in labels:
        return "Blocked"
    if "in-review" in labels or has_pr:
        return "In review"
    if "in-progress" in labels:
        return "In progress"
    return "Waiting"


def tickets(issues: list[dict], prs: list[dict], live: list[dict], now: datetime) -> list[dict]:
    pr_for: dict[int, dict] = {}
    for pr in prs:
        for n in linked(pr.get("body") or ""):
            pr_for[n] = pr
    live_on: dict[int, list[str]] = {}
    for w in live:
        if w["ref"] is None:
            continue
        number = w["ref"]
        # A run on a PR works for the ticket the PR closes.
        target = next((n for n, pr in pr_for.items() if pr["number"] == number), number)
        live_on.setdefault(target, []).append(w["role"])
    out = []
    for issue in issues:
        if "pull_request" in issue:
            continue
        labels = {lb["name"] for lb in issue.get("labels") or []}
        if "epic" in labels or "office-ops" in labels:
            continue
        created = when(issue["created_at"]) or now
        eta_text, eta = parse_eta(issue.get("body") or "", created)
        pr = pr_for.get(issue["number"])
        roles = live_on.get(issue["number"], [])
        dev = next((lb[5:] for lb in labels if lb.startswith("dev: ")), "")
        owner = next((nice(lb[6:]) for lb in labels if lb.startswith("role: ")), "")
        out.append({
            "number": issue["number"], "title": issue["title"], "url": issue["html_url"],
            "stage": stage_of(labels, bool(roles), bool(pr)), "dev": dev, "owner": owner,
            "working": sorted(set(roles)), "pr": pr["number"] if pr else None,
            "eta_text": eta_text, "eta": mel(eta) if eta else "", "eta_iso": eta.isoformat() if eta else "",
            # Late means the due date the page shows has passed, whether the ETA gave a date or a span of time.
            "overdue": bool(eta and eta < now),
            "priority": "priority: high" in labels or "priority" in labels,
            "kind": "Bug" if "bug" in labels else "Idea" if "idea" in labels else "Feature",
            "age_days": round((now - created).total_seconds() / 86400, 1),
            "updated": mel(when(issue["updated_at"]) or now),
        })
    order = ["Working now", "In review", "In progress", "Failed", "Blocked", "Waiting"]
    return sorted(out, key=lambda t: (order.index(t["stage"]), not t["priority"], t["eta_iso"] or "9", t["number"]))


def closed_recent(closed_issues: list[dict], now: datetime, days: int = 7) -> list[dict]:
    """Tickets (never PRs) closed in the last `days` days, newest first: the Tickets tab's Done column (#1525)."""
    start, seen, out = now - timedelta(days=days), set(), []
    rows = [(t, i) for i in closed_issues if "pull_request" not in i and (t := when(i.get("closed_at")))]
    for t, issue in sorted(rows, key=lambda r: r[0], reverse=True):
        if t < start or issue["number"] in seen:
            continue
        seen.add(issue["number"])
        labels = {lb["name"] for lb in issue.get("labels") or []}
        out.append({"number": issue["number"], "title": issue["title"], "url": issue["html_url"], "closed": mel(t),
                    "day": f"{day_label(t)} {t.astimezone(MELBOURNE):%b}",
                    "kind": "Bug" if "bug" in labels else "Idea" if "idea" in labels else "Feature"})
    return out


def pr_state(pr: dict) -> str:
    labels = {lb["name"] for lb in pr.get("labels") or []}
    if pr.get("draft"):
        return "Draft"
    if "merge-conflict" in labels:
        return "Merge conflict"
    if "changes-requested" in labels:
        return "Fixing review comments"
    if "ready-to-merge" in labels:
        return "Approved, merging"
    return "Waiting for review"


def open_prs(prs: list[dict], now: datetime) -> list[dict]:
    return [{"number": p["number"], "title": p["title"], "url": p["html_url"], "state": pr_state(p),
             "closes": sorted(linked(p.get("body") or "")), "author": (p.get("user") or {}).get("login", ""),
             "age_hours": round((now - (when(p["created_at"]) or now)).total_seconds() / 3600, 1)}
            for p in sorted(prs, key=lambda p: p["created_at"])]
