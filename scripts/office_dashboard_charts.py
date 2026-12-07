"""The office dashboard's charts and lists (#1711): counts per day and hour, failures, epics and the earning tracks.
Moved out of scripts/office_dashboard.py, which re-exports every name here."""

from __future__ import annotations

import re
from collections import Counter
from datetime import datetime, timedelta

from office_dashboard_base import _COST, day_label, day_start, group_of, hour_label, mel, parse_eta, when

# The earning tracks, Dilshan's top priority, with the launch dates on the ETA chart
# (dilshans-requests/earning/). An ETA line in the epic's own text wins over these.
EARNING_EPICS = {853: "2026-10-30", 854: "2026-10-31", 838: "2026-11-02"}
# On Gitea there are no epics with sub-issues: each track is the earning-labelled tickets whose title
# matches it (#856), with the same launch dates. (key, name, launch date or "", title pattern)
EARNING_TRACKS = [
    ("freelance", "Freelance: gigs and proposals", "2026-10-30",
     r"freelance|fiverr|upwork|legiit|peopleperhour|\bgigs?\b|\bproposals?\b"),
    ("shop", "Shop: digital products", "2026-10-31", r"^shop\b|gumroad|payhip|leanpub"),
    ("youtube", "YouTube Shorts", "2026-11-02", r"^(?:youtube|shorts?)\b"),
    ("autopilot", "Earning autopilot and team", "", r"autopilot|earning team"),
]


def per_day(stamps: list[datetime], now: datetime, days: int = 7) -> list[dict]:
    return [{"day": day_label(day_start(now, d)),
             "count": sum(1 for t in stamps if day_start(now, d) <= t < day_start(now, d - 1))}
            for d in range(days - 1, -1, -1)]


def jobs_by_hour(artifacts: list[dict], now: datetime) -> list[dict]:
    """Claude jobs finished per hour over the last 24 hours, by kind of work: every role
    run uploads one office-cost artifact."""
    hour0 = now.replace(minute=0, second=0, microsecond=0)
    rows = []
    for h in range(23, -1, -1):
        start, end = hour0 - timedelta(hours=h), hour0 - timedelta(hours=h - 1)
        kinds: Counter[str] = Counter()
        for a in artifacts:
            match, t = _COST.match(a.get("name", "")), when(a.get("created_at"))
            if match and t and start <= t < end:
                kinds[group_of(match.group(2))] += 1
        rows.append({"hour": hour_label(start),
                     **{k: kinds[k] for k in ("Building", "Checking", "Planning")}})
    return rows


def failures(runs: list[dict]) -> list[dict]:
    """Failed runs, newest first, one row per PR or ticket (its CI, security and review
    checks often fail together)."""
    rows: dict[str, dict] = {}
    for r in runs:
        title = r.get("display_title") or r.get("name", "")
        row = rows.setdefault(title, {"title": title, "workflows": [], "url": r.get("html_url"),
                                      "when": mel(when(r.get("updated_at")) or when(r["created_at"]))})
        if r.get("name") not in row["workflows"]:
            row["workflows"].append(r.get("name", ""))
    return list(rows.values())[:15]


def epics(issues: list[dict], now: datetime) -> list[dict]:
    out = []
    for issue in issues:
        labels = {lb["name"] for lb in issue.get("labels") or []}
        if "epic" not in labels or "pull_request" in issue:
            continue
        summary = issue.get("sub_issues_summary") or {}
        eta_text, eta = parse_eta(issue.get("body") or "", when(issue["created_at"]) or now)
        if not eta_text and issue["number"] in EARNING_EPICS:
            eta_text, eta = parse_eta(f"ETA: {EARNING_EPICS[issue['number']]}", now)
        out.append({"number": issue["number"], "title": re.sub(r"^Epic:\s*", "", issue["title"]),
                    "url": issue["html_url"], "done": summary.get("completed", 0), "total": summary.get("total", 0),
                    "earning": issue["number"] in EARNING_EPICS,
                    "eta": mel(eta).split(",")[0] if eta else eta_text})
    return sorted(out, key=lambda e: (not e["earning"], -e["total"]))


def earning_tracks(open_issues: list[dict], closed_issues: list[dict], now: datetime, web: str = "",
                   repo: str = "") -> list[dict]:
    """The earning tracks from earning-labelled tickets (Gitea, #856): done is closed, total is open plus closed."""
    counts = {key: [0, 0] for key, *_ in EARNING_TRACKS}
    counts["other"] = [0, 0]
    seen: set[int] = set()
    for done, group in ((False, open_issues), (True, closed_issues)):
        for issue in group:
            labels = {lb["name"] for lb in issue.get("labels") or []}
            if "earning" not in labels or "pull_request" in issue or issue["number"] in seen:
                continue
            seen.add(issue["number"])
            key = next((k for k, _, _, pat in EARNING_TRACKS if re.search(pat, issue["title"], re.I)), "other")
            counts[key][0] += done
            counts[key][1] += 1
    tracks = [(key, name, date) for key, name, date, _ in EARNING_TRACKS] + [("other", "Other earning work", "")]
    out = []
    for key, name, date in tracks:
        done, total = counts[key]
        if not total:
            continue
        eta = parse_eta(f"ETA: {date}", now)[1] if date else None
        out.append({"number": total, "title": name, "done": done, "total": total, "earning": True, "track": True,
                    "url": f"{web}/{repo}/issues?state=all&labels=earning&q={name.split(':')[0].split()[0]}",
                    "eta": mel(eta).split(",")[0] if eta else ""})
    return out
