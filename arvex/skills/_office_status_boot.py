"""Office status: "did the office come back?" after a restart (#1519), read from the boot check's file.

`scripts/office-pc/boot_check.py --state <data folder>` writes `office_bootcheck.json` with piece keys only. This
reads it and answers in fixed words, with no network and no Claude call. A missing or broken file, or one from before
this PC's last boot, is "I haven't checked since the restart yet.": it never says the office is back unless a check
since the boot said so. Only names from SPOKEN (and a runner name of the expected shape) are said out loud.
"""

from __future__ import annotations

import json
import re
from collections.abc import Callable
from datetime import datetime, timedelta, timezone
from pathlib import Path

from ..lifeline_base import boot_time
from ..watch.github import count_word
from ._office_status_text import _cap

BOOT_CHECK_FILE = "office_bootcheck.json"  # scripts/office-pc/boot_check.py's STATE_FILE; read here, never written
NOT_CHECKED = "I haven't checked since the restart yet."
MAX_NAMED = 5  # parts named out loud; the rest are "two other parts"
BOOT_SLACK = timedelta(minutes=2)  # the check's boot time (CIM) and this PC's (clock minus uptime) differ a little
SPOKEN = {"gitea": "Gitea", "docker": "Docker", "delivery-lead": "the Delivery Lead", "hq-refresh": "the HQ refresh",
          "watch-feed": "the watch feed", "claude-app": "the Claude app", "rc-session": "the Claude session",
          "office-alarm": "the office alarm", "merge-queue": "the merge queue", "rc-keepwarm": "the Claude keep-warm",
          "heartbeat-watch": "the heartbeat watch"}
_RUNNER = re.compile(r"runner:([A-Z][A-Z0-9-]{0,19})")
_BOOT = re.compile(r"(?:did|has) (?:the office|everything)(?: in the office)? (?:come|came) back(?: on)?"
                   r"(?: (?:after|since) (?:the |a )?(?:restart|reboot|update))?"
                   r"|is (?:the office|everything) back(?: (?:after|since) (?:the |a )?(?:restart|reboot|update))?")


def _said(key: str) -> str | None:
    if key in SPOKEN:
        return SPOKEN[key]
    if m := _RUNNER.fullmatch(key):
        return f"runner {m.group(1)}"
    return None


def _join(names: list[str]) -> str:
    return names[0] if len(names) == 1 else ", ".join(names[:-1]) + " and " + names[-1]


def boot_line(failing: list[str], total: int, unchecked: bool = False) -> str:
    """ "All ten office parts on this PC are back." or "Two parts on this PC are not back: runner DILSHAN-3 and
    Docker." The file covers this laptop only. `unchecked`: the runners weren't read (no administrator rights)."""
    tail = " I can't see the runners without administrator rights." if unchecked else ""
    if not failing:
        if total == 1:
            return "The office part on this PC is back." + tail
        return f"All {count_word(total)} office parts on this PC are back." + tail
    names = [n for n in (_said(k) for k in failing) if n][:MAX_NAMED]
    others = len(failing) - len(names)
    if others:
        names.append("one other part" if others == 1 else f"{count_word(others)} other parts")
    count = len(failing)
    head = "One part on this PC is not" if count == 1 else f"{_cap(count_word(count))} parts on this PC are not"
    return f"{head} back: {_join(names)}.{tail}"


def _keys(value: object) -> bool:
    return isinstance(value, list) and all(isinstance(k, str) for k in value)


def _parse(text: str) -> tuple[datetime, list[str], int, bool] | None:
    data = json.loads(text)
    if not isinstance(data, dict):
        return None
    booted = datetime.fromisoformat(str(data.get("boot_at")))
    failing, total, unchecked = data.get("failing"), data.get("total"), data.get("unchecked", [])
    if booted.tzinfo is None or not _keys(failing) or not _keys(unchecked):
        return None
    if not isinstance(total, int) or isinstance(total, bool) or total < max(len(failing), 1):
        return None
    return booted, failing, total, bool(unchecked)


def read_boot_line(data_dir: Path, booted: Callable[[], float] = boot_time) -> str:
    """The spoken answer from the last boot check. NOT_CHECKED when there is none since this PC's last boot."""
    try:
        found = _parse((data_dir / BOOT_CHECK_FILE).read_text(encoding="utf-8"))
    except (OSError, ValueError, TypeError):
        return NOT_CHECKED
    if found is None:
        return NOT_CHECKED
    checked_boot, failing, total, unchecked = found
    if checked_boot < datetime.fromtimestamp(booted(), timezone.utc) - BOOT_SLACK:
        return NOT_CHECKED
    return boot_line(failing, total, unchecked)
