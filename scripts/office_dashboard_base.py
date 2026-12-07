"""Shared helpers of the office dashboard (#1711): Melbourne times, the roles, the patterns, and an atomic write.

Moved out of scripts/office_dashboard.py, which re-exports every name here.
"""

from __future__ import annotations

import os
import re
import sys
from datetime import datetime, timedelta, timezone
from pathlib import Path
from types import ModuleType
from zoneinfo import ZoneInfo

from office_dashboard_eta import more_eta

MELBOURNE = ZoneInfo("Australia/Melbourne")

# Job names whose last part is one of these run Claude; everything else (dispatch, scope,
# start-ci, CI tests, auto-merge) is a plain robot step that costs nothing.
ROLE_NAMES = {
    "developer": "Developer", "fix": "Developer (fix round)", "resolve": "Conflict fixer",
    "recheck": "Re-checker", "designer": "Designer", "coo": "COO", "ideas": "Ideas scout",
    "lessons": "Lessons writer", "triage": "Triage", "claude": "Claude (on mention)",
    "role": "Role on label", "review": "Reviewer",
}
AGENTS = {p.stem for p in (Path(__file__).resolve().parent.parent / ".claude" / "agents").glob("*.md")}
BUILDING = {"developer", "fix", "resolve", "backend-developer", "frontend-developer", "voice-engineer", "ai-engineer",
            "ios-developer", "integrations-engineer", "automation-engineer", "ml-engineer", "prototyper",
            "devops-engineer", "reliability-engineer", "bug-fix-engineer"}
CHECKING = {"approver", "security-reviewer", "code-reviewer", "qa-tester", "mobile-qa-tester", "recheck", "review",
            "accessibility-specialist", "performance-engineer"}


_COST = re.compile(r"^office-cost-(\d+)c-\d+-\d+-(.+)-[0-9a-f]{6}$")
_ETA = re.compile(r"\bETA\b\W*\s*(.+)", re.IGNORECASE)
_DATE = re.compile(r"(\d{4}-\d{2}-\d{2})")
_SPAN = re.compile(r"(\d+(?:\.\d+)?)\s*(minute|min|hour|hr|day|week)s?", re.IGNORECASE)
# "- ETA ...", "## ETA", "> **ETA** ...", but not "ETA numbers look wrong" or an italic "*ETA numbers*"
_ETA_MARKED = re.compile(r"^\s*(?:(?:#+|[-*>])\s+)+\**ETA\b", re.IGNORECASE)
_ETA_COLON = re.compile(r"\bETA\**:", re.IGNORECASE)  # "ETA: ...", "**ETA:**"
_ETA_HEADING = re.compile(r"^\s*#+\s*\**ETA\b", re.IGNORECASE)  # "## ETA (rough)", the ETA on the next line
_CLOSES = re.compile(r"\b(?:close[sd]?|fix(?:e[sd])?|resolve[sd]?)\s+#(\d+)", re.IGNORECASE)
_HASH = re.compile(r"#(\d+)")
_JOB_PR = re.compile(r" number:(\d+)")  # a matrix job names its PR: "recheck (map[head:... number:1171])"
OFFICE_RUN = re.compile(r"^(Office|Review desk|PR review|Role on label|Claude on mention)")
LIVE = ("queued", "in_progress", "waiting", "pending", "requested")


def dash() -> ModuleType:
    """The office_dashboard module that is running: scripts.office_dashboard when imported, __main__ when run as a
    script. Tests patch gitea_get, gitea_job_log, gh_pages and WARNINGS on it, so moved code looks them up there."""
    for name in ("scripts.office_dashboard", "office_dashboard", "__main__"):
        module = sys.modules.get(name)
        if module is not None and hasattr(module, "refresh"):
            return module
    raise RuntimeError("scripts/office_dashboard.py is not loaded")


def write_atomic(path: str | Path, text: str) -> None:
    """Write beside the file, then rename over it, so a page reading it never sees half a file."""
    target = Path(path)
    tmp = target.with_name(target.name + ".tmp")
    try:
        tmp.write_text(text, encoding="utf-8")
        os.replace(tmp, target)
    except BaseException:
        tmp.unlink(missing_ok=True)
        raise


def when(stamp: str | None) -> datetime | None:
    return datetime.fromisoformat(stamp.replace("Z", "+00:00")) if stamp else None


def mel(t: datetime) -> str:
    """A time as Dilshan reads it, in Melbourne: "Tue 27 Oct, 8:25pm"."""
    local = t.astimezone(MELBOURNE)
    return f"{local:%a} {local.day} {local:%b}, {local.hour % 12 or 12}:{local:%M}{'am' if local.hour < 12 else 'pm'}"


def day_label(t: datetime) -> str:
    """ "Tue 27" in Melbourne (no %-d: Windows strftime doesn't have it)."""
    local = t.astimezone(MELBOURNE)
    return f"{local:%a} {local.day}"


def hour_label(t: datetime) -> str:
    """ "8pm" in Melbourne."""
    local = t.astimezone(MELBOURNE)
    return f"{local.hour % 12 or 12}{'am' if local.hour < 12 else 'pm'}"


def role_of(job_name: str) -> tuple[str, str] | None:
    """(display name, group) for a job that runs Claude, or None for a robot step.
    A reusable workflow's jobs show as "review / code-reviewer"; matrix jobs add " (...)"."""
    last = job_name.rsplit("/", 1)[-1].strip().split(" (")[0].strip()
    if last in AGENTS:
        name = nice(last)
    elif last in ROLE_NAMES:
        name = ROLE_NAMES[last]
    else:
        return None
    return name, group_of(last)


def group_of(role: str) -> str:
    return "Building" if role in BUILDING else "Checking" if role in CHECKING else "Planning"


def nice(role: str) -> str:
    """ "qa-tester" -> "QA tester", "ai-engineer" -> "AI engineer"."""
    short = {"qa": "QA", "ai": "AI", "ios": "iOS", "ml": "ML", "coo": "COO"}
    words = [short.get(w, w) for w in role.replace("-", " ").split()]
    if words and words[0] not in short.values():
        words[0] = words[0].capitalize()
    return " ".join(words)


def _is_eta_label(line: str) -> bool:
    """A line that gives the ticket's own ETA, not an aside "( ETA: Fri 27 Nov)" about other tickets."""
    if _ETA_MARKED.search(line):
        return True
    colon = _ETA_COLON.search(line)
    return colon is not None and line.count("(", 0, colon.start()) <= line.count(")", 0, colon.start())


def parse_eta(body: str, created: datetime) -> tuple[str, datetime | None]:
    """The ticket's ETA line as written, and the date it means: a YYYY-MM-DD date, or
    "1 day" / "2 hours" counted from when the ticket was opened. A line that names neither
    (say "see the ETA chart") or holds a date that doesn't exist only counts when no later
    line gives a real one.

    Only when no line has either, the looser words of `office_dashboard_eta` ("6 Nov", "tomorrow",
    "half a day") are read, and only from a labelled ETA line ("ETA: ...", "**ETA:**", "- ETA ...")
    or the first line under an "## ETA" heading, never from a passing "(ETA ...)" in a sentence
    about other tickets (#1233)."""
    first, labelled = "", []
    lines = (body or "").splitlines()
    for i, line in enumerate(lines):
        if _ETA_HEADING.search(line):
            below = next((lines[j].strip(" -*") for j in range(i + 1, len(lines)) if lines[j].strip()), "")
            if not below.startswith("#"):
                labelled.append(below)
        match = _ETA.search(line)
        if not match:
            continue
        text = re.split(r"\s+·\s+|\*\*", match.group(1))[0].strip(" .*:")
        if not re.search(r"\w", text):
            continue
        first = first or text
        if date := _DATE.search(text):
            try:
                day = datetime.fromisoformat(date.group(1)).replace(hour=23, minute=59, tzinfo=MELBOURNE)
            except ValueError:  # 2026-02-30, written by hand or by a role
                continue
            return text, day.astimezone(timezone.utc)
        if span := _SPAN.search(text):
            n, unit = float(span.group(1)), span.group(2).lower()
            hours = {"minute": n / 60, "min": n / 60, "hour": n, "hr": n, "day": n * 24, "week": n * 168}[unit]
            return text, created + timedelta(hours=hours)
        if _is_eta_label(line):
            labelled.append(text)
    for text in labelled:
        if (more := more_eta(text, created)) is not None:
            return text, more
    return first, None


def week_start(now: datetime) -> datetime:
    """When the Claude plan's week began: the last Monday 10:00 in Melbourne."""
    local = now.astimezone(MELBOURNE)
    start = (local - timedelta(days=local.weekday())).replace(hour=10, minute=0, second=0, microsecond=0)
    if start > local:
        start -= timedelta(days=7)
    return start.astimezone(timezone.utc)


def day_start(now: datetime, days_back: int = 0) -> datetime:
    local = now.astimezone(MELBOURNE).replace(hour=0, minute=0, second=0, microsecond=0) - timedelta(days=days_back)
    return local.astimezone(timezone.utc)
