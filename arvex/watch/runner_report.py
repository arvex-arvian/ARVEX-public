"""PRIVATE's runner pause, carried in its keep-warm beat (#1665).

PRIVATE's runner stops taking jobs while Dilshan uses it or memory is low (scripts/office-pc/private_pause.py), so
Gitea shows it offline. PRIVATE adds an optional `runner` field to the beat it already posts to DILSHAN every minute:
`{"state": "paused", "reason": "in use", "since": "<iso>"}`. DILSHAN keeps it in data/runner_pauses.json with when it
came and until when it counts (`at` + FRESH). While a report says paused or draining and is that fresh, the office
alarm and ARVEX's office alerts leave that runner out of "Runner offline"; scripts/office-pc/runner_guard.py skips its
`offline:` push, and the health page shows its row. No report for FRESH: the offline alarms fire as before.
"""

from __future__ import annotations

import json
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any, Final

from ..config.paths import PROJECT_ROOT
from .office_state import _iso, _time, save_atomic

REPORT_FILE: Final = "runner_pauses.json"  # next to rc_beats.json in data/
DEFAULT_PATH = PROJECT_ROOT / "data" / REPORT_FILE  # tests point it elsewhere (conftest)
FRESH: Final = timedelta(minutes=15)  # an older report hides nothing: PRIVATE may really be down
FUTURE_SLACK: Final = timedelta(minutes=5)  # the same slack as the beat's own time
STATES: Final = ("running", "draining", "paused")
PLANNED: Final = frozenset({"draining", "paused"})
REASONS: Final = ("in use", "low memory", "fallback")  # fallback: going down to 2 jobs, activity unknown
MAX_TEXT: Final = 40
_FIELDS: Final = frozenset({"state", "reason", "since"})


def parse_runner(data: Any, now: datetime) -> dict[str, str | None] | None:
    """The `runner` field if it is whole and plausible, else None: a known state, a known reason (none while
    running), no string over MAX_TEXT, a `since` that isn't in the future."""
    if not isinstance(data, dict) or set(data) != _FIELDS:
        return None
    if any(isinstance(v, str) and len(v) > MAX_TEXT for v in data.values()):
        return None
    state, reason, since = data["state"], data["reason"], _time(data["since"])
    if state not in STATES or since is None or since - now > FUTURE_SLACK:
        return None
    bad_reason = reason is not None if state == "running" else reason not in REASONS
    if bad_reason:
        return None
    return {"state": state, "reason": reason, "since": _iso(since)}


def read_reports(path: Path | None = None) -> dict[str, dict[str, Any]]:
    """The saved reports by runner name. Missing or broken: none."""
    try:
        data = json.loads((path or DEFAULT_PATH).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}
    runners = data.get("runners") if isinstance(data, dict) and data.get("v") == 1 else None
    return {k: v for k, v in runners.items() if isinstance(v, dict)} if isinstance(runners, dict) else {}


def save_report(path: Path, name: str, runner: dict[str, str | None] | None, now: datetime) -> None:
    """Keep `name`'s newest report, or drop it when the beat carried none (or a bad one). Raises OSError."""
    reports = read_reports(path)
    if runner is None:
        if reports.pop(name, None) is None:
            return  # nothing to drop: no write every minute before the pause is installed
    else:
        reports[name] = {**runner, "at": _iso(now), "until": _iso(now + FRESH)}
    save_atomic(path, json.dumps({"v": 1, "runners": reports}))


def planned_pauses(path: Path | None = None, now: datetime | None = None) -> frozenset[str]:
    """Runners on a reported pause (paused or draining) that is under FRESH old. Never raises."""
    now = now or datetime.now(timezone.utc)
    out = set()
    for name, report in read_reports(path).items():
        until = _time(report.get("until"))
        if report.get("state") in PLANNED and until is not None and now < until <= now + FRESH:  # never for good
            out.add(name)
    return frozenset(out)


def without_runners(answer: Any, names: frozenset[str]) -> Any:
    """Gitea's /actions/runners answer with `names` left out; anything else as it came."""
    if not names or not isinstance(answer, dict) or not isinstance(answer.get("runners"), list):
        return answer
    kept = [r for r in answer["runners"] if not (isinstance(r, dict) and r.get("name") in names)]
    return {**answer, "runners": kept}
