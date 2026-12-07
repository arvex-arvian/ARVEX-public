"""HQ CARDS (#1183): EARNINGS, VIDEOS, CALENDAR, REPORTS and ACCOUNTS from files in the repo, and build(), which puts
hq-extra.json together. Pure, no network; scripts/hq_data.py re-exports these names (moved here in #1772)."""

from __future__ import annotations

import json
import os
import re
import sys
from datetime import datetime, time, timedelta, timezone
from pathlib import Path

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from hq_data_usage import DAYS, MELBOURNE, _read, screenshot_readings, usage, usage_day  # noqa: E402

# The video schedule Dilshan set (2 a week per channel). Slot times follow arvex/youtube/channels.py
# (Revo alternates A/B; its slot A is used here).
SCHEDULE = (("Revo", ("Mon", "Thu"), time(11, 0)), ("Nova", ("Tue", "Fri"), time(11, 0)),
            ("Byte", ("Wed", "Sat"), time(12, 0)))

REPORTS_DIR = "dilshans-requests/daily-reports"
EARNING_DOCS = ("dilshans-requests/earning", "docs/earning")
LIVE_TABLE_DOC = "docs/earning-handover.md"  # its "What is live today" table lists the live sites
PROPOSAL_DOC = "dilshans-requests/earning/2026-10-27-earning-proposal/README.md"  # its "Earning track" table
PLATFORMS = ("Fiverr", "Upwork", "Gumroad", "Legiit", "Payhip", "Contra", "Etsy", "Amazon KDP", "YouTube", "Pinterest")


# ---- CARDS ---------------------------------------------------------------------------------------------------
def _table_rows(text: str, first_header: str) -> list[list[str]]:
    """The body rows of the first Markdown table whose first header cell is `first_header`."""
    rows, inside = [], False
    for line in text.splitlines():
        cells = [c.strip() for c in line.strip().strip("|").split("|")] if line.strip().startswith("|") else None
        if cells is None:
            if inside:
                break
            continue
        if not inside:
            inside = cells[0].lower() == first_header.lower()
            continue
        if not all(set(c) <= set("-: ") for c in cells):
            rows.append(cells)
    return rows


def earnings(root: Path) -> dict:
    """$0 and not measured until a sales feed is connected; the earning tracks from the proposal's table."""
    tracks = []
    for cells in _table_rows(_read(root / PROPOSAL_DOC), "Earning track"):
        match = re.match(r"(.+?)\s*\(#(\d+)\)", cells[0])
        if match:
            tracks.append({"name": match.group(1), "ticket": int(match.group(2))})
    return {"usd": 0, "measured": False, "tracks": len(tracks), "track_names": [t["name"] for t in tracks],
            "source": PROPOSAL_DOC}


def _slot_at(day: datetime, at: time) -> datetime:
    return day.replace(hour=at.hour, minute=at.minute, second=0, microsecond=0)


def next_post(now: datetime) -> dict | None:
    """The next scheduled Short after `now`, in Melbourne time."""
    local = now.astimezone(MELBOURNE)
    for ahead in range(8):
        day = local + timedelta(days=ahead)
        posts = sorted((_slot_at(day, at), name) for name, days, at in SCHEDULE if DAYS[day.weekday()] in days)
        for when, name in posts:
            if when > local:
                return {"channel": name, "day": DAYS[when.weekday()], "at": when.isoformat(timespec="minutes"),
                        "hours": round((when - local).total_seconds() / 3600, 1)}
    return None


def uploads(shorts_dir: Path | None) -> list[dict]:
    """The Shorts upload log (`uploaded.jsonl`, arvex/youtube/upload.py): channel and time only."""
    if shorts_dir is None:
        return []
    out = []
    for line in _read(shorts_dir / "uploaded.jsonl").splitlines():
        try:
            record = json.loads(line)
        except ValueError:
            continue
        if isinstance(record, dict):
            out.append({key: str(record.get(key) or "") for key in ("channel", "uploaded_at", "publish_at")})
    return out


def public_videos(path: Path | None) -> dict:
    """What the bug watch feed last read from YouTube's public feeds, per channel (#1259)."""
    try:
        channels = json.loads(_read(path)).get("channels") if path else None
    except (ValueError, AttributeError):
        return {}
    return channels if isinstance(channels, dict) else {}


def videos(now: datetime, shorts_dir: Path | None, public: dict | None = None) -> dict:
    connected = shorts_dir is not None and (shorts_dir / "uploaded.jsonl").is_file()
    log = uploads(shorts_dir) if connected else []
    if not log and public:  # the upload log is on the other laptop: use what YouTube itself shows
        connected = True
        log = [{"channel": key, "uploaded_at": str(v.get("published") or "")}
               for key, seen in public.items() if isinstance(seen, list) for v in seen if isinstance(v, dict)]
    channels = []
    for name, days, at in SCHEDULE:
        mine = [r for r in log if r["channel"].lower() == name.lower()]
        channels.append({"name": name, "days": list(days), "slot": at.strftime("%H:%M"),
                         "published": len(mine) if connected else None,
                         "last_upload": max((r["uploaded_at"] for r in mine), default=None) if connected else None})
    return {"stats_connected": connected, "per_week": sum(len(c["days"]) for c in channels),
            "published": len(log) if connected else None,
            "last_upload": max((r["uploaded_at"] for r in log), default=None) if connected else None,
            "channels": channels, "next": next_post(now)}


def calendar(now: datetime) -> dict:
    local = now.astimezone(MELBOURNE)
    today = DAYS[local.weekday()]
    return {"today": f"{today} {local.day} {local.strftime('%b')}",
            "posts_today": [name for name, days, _ in SCHEDULE if today in days],
            "week": {d: [name for name, days, _ in SCHEDULE if d in days] for d in DAYS},
            "next_post": next_post(now), "usage": usage_day(now)}


_REPORT = re.compile(r"^(\d{4}-\d{2}-\d{2})-(.+)\.(md|html)$")


def reports(root: Path) -> dict:
    """The newest daily report (date and repo path; the HTML copy when there is one) and how many there are."""
    found: dict[tuple[str, str], dict] = {}
    folder = root / REPORTS_DIR
    for p in sorted(folder.iterdir()) if folder.is_dir() else []:
        match = _REPORT.match(p.name)
        if not match:
            continue
        key = (match.group(1), match.group(2))
        if key not in found or match.group(3) == "html":
            found[key] = {"date": match.group(1), "name": match.group(2).replace("-", " "),
                          "path": f"{REPORTS_DIR}/{p.name}"}
    if not found:
        return {"count": 0, "latest": None, "recent": []}
    newest = max(found)  # by date, then name: "pm" after "am" on the same day
    recent = [found[key] for key in sorted(found, reverse=True)[:10]]  # for the CARDS details panel (#1194)
    return {"count": len(found), "latest": found[newest], "recent": recent}


def accounts(root: Path) -> dict:
    """Earning platforms from the repo's earning docs: LIVE when the handover's "What is live today" table lists
    the site, otherwise IN PLAN when an earning doc names it. Names and status only."""
    handover = _read(root / LIVE_TABLE_DOC)
    section = handover.split("What is live today", 1)[1] if "What is live today" in handover else ""
    live = {cells[0].lower() for cells in _table_rows(section, "Site")}
    text = handover
    for folder in EARNING_DOCS:
        base = root / folder
        for p in sorted(base.rglob("*.md")) if base.is_dir() else []:
            text += "\n" + _read(p)
    out = []
    for name in PLATFORMS:
        if name.lower() in live:
            out.append({"name": name, "status": "LIVE"})
        elif re.search(r"\b" + re.escape(name) + r"\b", text, re.IGNORECASE):
            out.append({"name": name, "status": "IN PLAN"})
    return {"platforms": out, "count": len(out), "live": sum(p["status"] == "LIVE" for p in out),
            "source": LIVE_TABLE_DOC}


def build(*, now: datetime, root: Path, inbox: list[dict] | None, shorts_dir: Path | None = None,
          inbox_error: str | None = None, off: list[dict] | None = None, public: dict | None = None,
          inbox_last_ok: str | None = None, answered: list[dict] | None = None,
          watch_state: dict | None = None, pacer_step: Path | None = None) -> dict:
    return {"version": 1, "updated_at": now.astimezone(timezone.utc).isoformat(timespec="seconds"),
            "inbox": inbox, "inbox_error": inbox_error, "inbox_last_ok": inbox_last_ok,
            "answered_waiting": answered if answered is not None else [], "off_workflows": off,
            "cards": {"earnings": earnings(root), "videos": videos(now, shorts_dir, public), "calendar": calendar(now),
                      "reports": reports(root), "accounts": accounts(root)},
            "usage": usage(now, screenshot_readings(root), watch_state, root, pacer_step)}
