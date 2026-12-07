"""Office status: the alarm's self-check lines and the OK queue read (split from office_status.py, #1747)."""

from __future__ import annotations

import logging
from pathlib import Path

from ..autopilot import jobs as autopilot_jobs
from ..autopilot.oks import OkItem
from ..watch.github import count_word
from ..watch.local_checks import LOCAL_IDS
from ..watch.office_state import load_alarm_state
from ..watch.self_checks import SELF_IDS

log = logging.getLogger("arvex.skills.office_status")  # one logger name for the skill, as before (#1747)

SELF_CHECK_FILE = "office_selfcheck.json"  # the office alarm's (scripts/office_alarm.py), read here, never written
LOCAL_CHECK_FILE = "office_localcheck.json"
# What each open self-check id is called out loud (#1378). Fixed words: only a runner's name, already checked for
# shape by the state's loader, is said from the file.
_SPOKEN_ONE = {"settings_invalid": "the office settings file is broken",
               "settings_keys": "the office settings file is missing a section",
               "feed_stale": "the bug watch feed has stopped",
               "hq_stale": "the HQ data is out of date",
               "restart_failed:feed": "the bug watch feed is down and couldn't be restarted",
               "release_overdue": "a release is overdue",
               "helper_down": "the merge helper has stopped",
               "helper_quiet": "the merge helper has gone quiet with PRs waiting"}
_SPOKEN_MANY = {"workflow_disabled:": ("office workflow is switched off", "office workflows are switched off"),
                "timer_late:": ("office timer has stopped", "office timers have stopped"),
                "pr_no_ci:": ("PR has had no CI for hours", "PRs have had no CI for hours")}


def self_check_lines(ids: list[str]) -> str:
    """ "Self-check: the office settings file is broken, and runner DILSHAN-3 is down and couldn't be restarted."
    from the alarm's open ids. "" when there are none."""
    parts: list[str] = []
    for cid in sorted(set(ids)):
        if cid in _SPOKEN_ONE:
            parts.append(_SPOKEN_ONE[cid])
        elif cid.startswith("restart_failed:"):
            parts.append(f"runner {cid.split(':', 1)[1]} is down and couldn't be restarted")
        elif cid.startswith("runner_unseen:") and f"restart_failed:{cid.split(':', 1)[1]}" not in ids:
            parts.append(f"runner {cid.split(':', 1)[1]} is down")
    for kind, (one, many) in _SPOKEN_MANY.items():
        if n := sum(1 for cid in ids if cid.startswith(kind)):
            parts.append(f"one {one}" if n == 1 else f"{count_word(n)} {many}")
    if not parts:
        return ""
    said = parts[0] if len(parts) == 1 else ", ".join(parts[:-1]) + ", and " + parts[-1]
    return f"Self-check: {said}."


def read_self_check_ids(data_dir: Path) -> list[str]:
    """The ids the office alarm's self-check and local check have open, from their state files. Ids only; a file
    that is missing or broken gives none."""
    ids: list[str] = []
    for name, valid in ((SELF_CHECK_FILE, SELF_IDS), (LOCAL_CHECK_FILE, LOCAL_IDS)):
        ids += load_alarm_state(data_dir / name, valid)["problems"]
    return ids


def _waiting_oks() -> list[OkItem] | None:
    """The OK queue's waiting items, or None when it can't be read (the autopilot isn't loaded)."""
    queue = autopilot_jobs.QUEUE
    if queue is None:
        return None
    try:
        return list(queue.waiting())
    except Exception as exc:  # noqa: BLE001 - a broken item leaves the OK part out, never the whole answer
        log.warning("The OK queue couldn't be read for the asks (%s)", type(exc).__name__)
        return None
