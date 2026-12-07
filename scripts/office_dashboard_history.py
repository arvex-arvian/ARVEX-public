"""The office dashboard's history.json for the "Over time" charts (#1711). Moved out of scripts/office_dashboard.py,
which re-exports every name here."""

from __future__ import annotations

import json
from collections import Counter
from datetime import datetime, timedelta, timezone
from pathlib import Path

from office_dashboard_base import _COST, group_of, when

# History for the "Over time" charts. data.json is one moment; history.json keeps the last
# 30 days. Each publish reads the live history.json back from Pages, adds this run's snapshot and
# events, and publishes it again, so it needs no branch and no service.
HISTORY_DAYS = 30
SLOT = timedelta(minutes=15)  # job and failure counts are kept per quarter hour
FRESH = timedelta(hours=24)  # newer slots are recounted from GitHub each run; older ones are kept as saved


def slot_key(t: datetime) -> str:
    t = t.astimezone(timezone.utc)
    return t.replace(minute=t.minute - t.minute % 15, second=0, microsecond=0).strftime("%Y-%m-%dT%H:%MZ")


def iso(t: datetime) -> str:
    return t.astimezone(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def snapshot(data: dict) -> dict:
    """The point-in-time numbers that only exist if we write them down every run."""
    busy = Counter(w["group"] for w in data["working_now"] if w.get("status") == "in_progress")  # not queued ones
    stages = data["stages"]
    return {"t": data["generated_at"][:19] + "Z", "building": busy["Building"], "checking": busy["Checking"],
            "planning": busy["Planning"], "open_prs": len(data["prs"]), "open_tickets": len(data["tickets"]),
            "waiting": stages.get("Waiting", 0), "stuck": stages.get("Failed", 0) + stages.get("Blocked", 0),
            "paused": int(data["settings"].get("paused", False))}


def events(*, issues: list[dict], prs: list[dict], closed_prs: list[dict], closed_issues: list[dict],
           failed: list[dict], artifacts: list[dict], releases: list[dict]) -> dict:
    """What happened, keyed so that the same thing seen by two runs is counted once."""
    tickets_all = [i for i in issues + closed_issues if "pull_request" not in i]
    jobs: dict[str, dict[str, list]] = {}
    for a in artifacts:
        match, t = _COST.match(a.get("name", "")), when(a.get("created_at"))
        if match and t:
            cell = jobs.setdefault(slot_key(t), {}).setdefault(group_of(match.group(2)), [0, 0.0])
            cell[0] += 1
            cell[1] = round(cell[1] + int(match.group(1)) / 100, 2)
    # One failure per PR or ticket per quarter hour: its CI, security and review checks often fail together.
    titles: dict[str, set[str]] = {}
    failed_runs: Counter[str] = Counter()
    for r in failed:
        if t := when(r.get("updated_at")) or when(r.get("created_at")):
            titles.setdefault(slot_key(t), set()).add(r.get("display_title") or r.get("name", ""))
            failed_runs[slot_key(t)] += 1
    return {
        "pr_opened": {str(p["number"]): iso(when(p["created_at"])) for p in prs + closed_prs if p.get("created_at")},
        "pr_merged": {str(p["number"]): iso(when(p["merged_at"])) for p in closed_prs if p.get("merged_at")},
        "ticket_opened": {str(i["number"]): iso(when(i["created_at"])) for i in tickets_all if i.get("created_at")},
        "ticket_done": {str(i["number"]): iso(when(i["closed_at"])) for i in closed_issues
                        if "pull_request" not in i and i.get("closed_at")
                        and i.get("state_reason") in (None, "completed")},
        "releases": {r["tag_name"]: iso(when(r["published_at"])) for r in releases
                     if r.get("published_at") and not r.get("draft")},
        "jobs": jobs,
        "failed": {k: len(v) for k, v in titles.items()},
        "failed_runs": dict(failed_runs),
    }


def merge_history(old: dict, new_events: dict, snap: dict, now: datetime, covers: dict[str, datetime]) -> dict:
    """The saved history plus this run, trimmed to HISTORY_DAYS. `covers` says how far back this
    run's GitHub reads reach for each kind of event, so the page shows "no records" before that
    instead of a false zero."""
    start = now - timedelta(days=HISTORY_DAYS)
    fresh = slot_key(now - FRESH)
    old_events = old.get("events") or {}
    merged: dict = {}
    for kind, items in new_events.items():
        saved = old_events.get(kind) or {}
        if kind in ("jobs", "failed", "failed_runs"):
            # GitHub's own records are complete for the last day; before that the saved counts win,
            # since artifacts expire and the failure listing only reaches back 25 hours.
            both = {**saved, **{k: v for k, v in items.items() if k >= fresh or k not in saved}}
        else:
            both = {**saved, **items}
        stamp = (lambda k, v: k) if kind in ("jobs", "failed", "failed_runs") else (lambda k, v: v)
        merged[kind] = {k: v for k, v in both.items()
                        if kind == "releases" or (safe_when(stamp(k, v)) or start - SLOT) >= start}
    snaps = [s for s in old.get("snapshots") or [] if s.get("t") and s["t"] < snap["t"]] + [snap]
    # Every snapshot for the last 2 days, then one an hour, so a month stays small.
    thin, hours = [], set()
    for s in snaps:
        t = safe_when(s["t"])
        if not t or t < start:
            continue
        if t < now - timedelta(days=2):
            if s["t"][:13] in hours:
                continue
            hours.add(s["t"][:13])
        thin.append(s)
    old_covers = old.get("covers") or {}
    return {"updated": iso(now), "days": HISTORY_DAYS,
            "covers": {k: max(iso(start), min(filter(None, [old_covers.get(k), iso(v)]))) for k, v in covers.items()},
            "snapshots": thin, "events": merged}


def safe_when(stamp) -> datetime | None:
    """A saved time, or None for one that doesn't parse: one bad entry must not stop every later run."""
    try:
        return when(stamp) if isinstance(stamp, str) else None
    except ValueError:
        return None


def read_history(path: str | None) -> dict:
    """The saved history; none at all (the first run) is {}. One that is there but unreadable stops the
    run, so the publish is skipped and the good copy on the page is kept rather than overwritten."""
    if not path or not Path(path).is_file():
        return {}
    try:
        old = json.loads(Path(path).read_text())
    except ValueError as err:
        raise SystemExit(f"The saved history.json can't be read ({err}); not publishing, so it isn't lost.") from err
    if not isinstance(old, dict):
        raise SystemExit("The saved history.json isn't a history; not publishing, so it isn't lost.")
    return old
