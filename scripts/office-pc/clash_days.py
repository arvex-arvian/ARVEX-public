"""Clashes per day (#1934): which PRs needed the builder for a conflict, by Melbourne date, for the health page.

A clash is a PR the Delivery Lead's conflict guard dropped ("#N has a real conflict" in its own log) or one the merge
helper's catch-up gave up on ("#N real conflict in ..." or "#N own change clashes with main ...", both "needs the
builder", in auto-merge2.log). The same PR counts once a day. The Delivery Lead runs check() each round
(lead_guards.after_merge): it reads only the lines added to both logs since the last round (offsets kept in state), so a
skipped round loses nothing, and each line counts on the date stamped on it. A day the counter ran with no clash is 0;
a day it never ran is "no data" and shows "–".

state["clash_days"] is {"YYYY-MM-DD": [PR numbers]} for the last KEEP_DAYS days. Report only: no pushes, no tickets.
The log and the page get numbers only.
"""
from __future__ import annotations

import datetime as dt
import pathlib
import re
import time

try:
    from zoneinfo import ZoneInfo

    MELBOURNE = ZoneInfo("Australia/Melbourne")
except Exception:  # noqa: BLE001 - no tz database on this Python: the office PC's own clock is Melbourne time
    MELBOURNE = None

HELPER_LOG = pathlib.Path(r"C:\gitea\log\auto-merge2.log")  # auto_merge2.py's log (merge_catch_up writes the lines)
KEEP_DAYS = 14
GOAL = 1  # #1934: done when 7 days in a row have at most this many clashes
READ_CAP = 2 * 1024 * 1024  # a log that grew more than this since the last round is read from its last 2 MB
CLASH = re.compile(r"#(\d+) (?:has a real conflict:|real conflict in .*needs the builder"
                   r"|own change clashes with main .*needs the builder)")
STAMP = re.compile(r"^(\d{2} [A-Za-z]{3}) \d{2}:\d{2} ")


def today(now: float | None = None) -> dt.date:
    return dt.datetime.fromtimestamp(time.time() if now is None else now, MELBOURNE).date()


def new_lines(path: pathlib.Path, pos: int | None) -> tuple[list[str], int, bool]:
    """The lines added since `pos`, the new offset, and whether READ_CAP skipped older lines. The first read starts at
    the end (no old days are guessed); a log that got shorter (rotated, cut) is read from the start. A missing log has
    no lines."""
    try:
        size = path.stat().st_size
    except FileNotFoundError:
        return [], 0, False
    if pos is None:
        return [], size, False
    if size < pos:
        pos = 0
    capped = size - READ_CAP > pos
    if capped:
        pos = size - READ_CAP - 1  # one byte early, to see whether the cap cut a line
    with path.open("rb") as f:
        f.seek(pos)
        data = f.read(size - pos)
    start = data.find(b"\n") + 1 if capped else 0  # a cut line's stampless tail must not count today
    end = data.rfind(b"\n") + 1  # a line still being written waits for the next round
    return data[start:max(start, end)].decode("utf-8", "replace").splitlines(), pos + end, capped


def day_of(line: str, day: dt.date) -> dt.date:
    """The date stamped on a log line ("01 Dec 09:14 ..."); a line with no readable stamp counts today."""
    m = STAMP.match(line)
    if not m:
        return day
    try:
        stamped = dt.datetime.strptime(f"{m.group(1)} {day.year}", "%d %b %Y").date()
    except ValueError:
        return day
    return stamped.replace(year=day.year - 1) if stamped > day else stamped  # a December line read in January


def check(lead_log: pathlib.Path, log, state: dict, helper_log: pathlib.Path = HELPER_LOG,
          now: float | None = None) -> list[str]:
    """Count the clashes logged since the last round. Returns the PR numbers newly counted."""
    day = today(now)
    days = state.setdefault("clash_days", {})
    days.setdefault(day.isoformat(), [])  # the counter ran today: a day with no clash is 0, not "no data"
    pos = state.setdefault("clash_log_pos", {})
    reads = {key: new_lines(path, pos.get(key)) for key, path in (("lead", lead_log), ("helper", helper_log))}
    lines = []
    for key, (got, pos[key], capped) in reads.items():  # offsets move only once both logs were read
        lines += got
        if capped:
            log(f"clash count: read only the last 2 MB of {key} log")
    counted = []
    for line in lines:
        m = CLASH.search(line)
        if not m:
            continue
        n, when = m.group(1), day_of(line, day)
        prs = days.setdefault(when.isoformat(), [])
        if n in prs:
            continue
        prs.append(n)
        counted.append(n)
        log(f"clash today #{n} ({len(prs)} today)" if when == day else f"clash on {when} #{n} ({len(prs)} that day)")
    oldest = (day - dt.timedelta(days=KEEP_DAYS - 1)).isoformat()
    state["clash_days"] = {d: prs for d, prs in sorted(days.items()) if oldest <= d <= day.isoformat()}
    return counted


def week(state: dict, day: dt.date) -> list[int | None]:
    """The 7 days before `day`, oldest first: each day's count, or None for a day with no data."""
    days = state.get("clash_days") or {}
    out = []
    for back in range(7, 0, -1):
        prs = days.get((day - dt.timedelta(days=back)).isoformat())
        out.append(None if prs is None else len(prs))
    return out


def row(state: dict, now: float | None = None) -> dict:
    """The health page row (HQ's Watch tab shows that page): today's count, the last 7 days and the goal."""
    day = today(now)
    counts = week(state, day)
    met = all(c is not None and c <= GOAL for c in counts)
    shown = " ".join("–" if c is None else str(c) for c in counts)
    now_count = len((state.get("clash_days") or {}).get(day.isoformat()) or [])
    return {"name": "PR clashes", "state": "info",
            "detail": f"Clashes: today {now_count} · last 7 days {shown} · goal {'met' if met else 'not met'}"}
