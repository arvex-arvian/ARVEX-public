"""The autopilot's day summary (#980): what it did today, in one spoken line or a few report lines.

Reads `data/autopilot/log.jsonl`, the one line per run the routine writes (time, job, result). Runs of
jobs that aren't built yet are left out. Counts and result lines only, never money amounts or names:
the result lines are already short counts ("2 reply drafts", "no new sales").
"""

from __future__ import annotations

import json
import logging
from collections import Counter
from datetime import date, datetime
from pathlib import Path

from .routine import NOT_BUILT_LINE, spoken_name

log = logging.getLogger(__name__)

FAILED_LINE = "failed"  # the result line the routine writes for a failed run


def read_log(path: Path) -> list[dict]:
    """Every readable line of the log. A missing file is no runs; a broken line is skipped."""
    try:
        text = path.read_text(encoding="utf-8")
    except FileNotFoundError:
        return []
    entries = []
    for line in text.splitlines():
        try:
            entry = json.loads(line)
        except json.JSONDecodeError:
            continue
        if isinstance(entry, dict) and isinstance(entry.get("job"), str) and isinstance(entry.get("time"), str):
            entries.append(entry)
    return entries


def runs_on(entries: list[dict], day: date) -> list[dict]:
    """The runs of `day`, oldest first, without the "not built yet" skips."""
    found = []
    for e in entries:
        try:
            when = datetime.fromisoformat(e["time"])
        except ValueError:
            continue
        result = str(e.get("result") or "")
        if when.date() == day and not result.startswith(NOT_BUILT_LINE):
            found.append({**e, "result": result})
    return sorted(found, key=lambda e: e["time"])


def _times(n: int) -> str:
    return "once" if n == 1 else "twice" if n == 2 else f"{n} times"


def spoken_summary(runs: list[dict], today: bool = True) -> str:
    """"Today the autopilot ran 4 jobs: the email check 3 times, last 2 reply drafts; the sales check once,
    no new sales." Failures are named at the end."""
    when = "Today" if today else "That day"
    if not runs:
        return f"{when} the autopilot hasn't run any jobs." if today else f"{when} the autopilot ran no jobs."
    counts = Counter(r["job"] for r in runs)
    last = {r["job"]: r["result"] for r in runs if r["result"] != FAILED_LINE}
    failed = Counter(r["job"] for r in runs if r["result"] == FAILED_LINE)
    parts = []
    for job, n in counts.items():
        part = f"{spoken_name(job)} {_times(n)}"
        if job in last:
            part += f", {last[job].rstrip('.')}"
        parts.append(part)
    total = sum(counts.values())
    line = f"{when} the autopilot ran {total} job{'s' if total != 1 else ''}: " + "; ".join(parts) + "."
    if failed:
        names = ", ".join(f"{spoken_name(job)} {_times(n)}" for job, n in failed.items())
        line += f" Failed: {names}."
    return line


def report_lines(runs: list[dict], day: date) -> list[str]:
    """The same day as Markdown lines for a written report: one line per job (in the order they first ran) with
    its count, failures and last good result. A run missing its job or result is left out."""
    runs = [r for r in runs if isinstance(r.get("job"), str) and isinstance(r.get("result"), str)]
    lines = [f"Autopilot on {day.isoformat()}: {len(runs)} run{'s' if len(runs) != 1 else ''}."]
    by_job: dict[str, list[str]] = {}
    for r in runs:
        by_job.setdefault(r["job"], []).append(r["result"])
    for job, results in by_job.items():
        bad = results.count(FAILED_LINE)
        good = [x for x in results if x != FAILED_LINE]
        line = f"- {spoken_name(job)}: {_runs(len(results))}"
        if bad:
            line += f", {bad} failed"
        if good:
            line += f", last: {good[-1].rstrip('.')}"
        lines.append(line)
    return lines


def _runs(n: int) -> str:
    return f"{n} run{'s' if n != 1 else ''}"


def summary_for(path: Path, day: date, today: bool = True) -> str:
    return spoken_summary(runs_on(read_log(path), day), today)
