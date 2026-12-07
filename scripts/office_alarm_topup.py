"""The office alarm's rules for the hourly queue top-up (moved out of scripts/office_alarm.py, #1725).

Two pushes, each once, and once more when it clears:
- queue_dry: under DRY_BELOW tickets ready, a developer slot free and nothing could be added, for DRY_AFTER (2 hours,
  #1593): pushed once, with the one change only Dilshan can make. Only feeding clears it (a ticket added, or
  DRY_BELOW ready); while every slot is busy it is left as it is.
- queue_unreadable: the top-up couldn't read Gitea UNREADABLE_RUNS runs in a row. From 15 to 18 Nov one bad ticket
  timeline stopped every run and nobody was told (#1725). The count of such runs in a row is kept in the state file
  (office_topup.json) as `unreadable_runs`; any run that isn't unreadable sets it back to 0.
"""

from __future__ import annotations

from datetime import datetime
from pathlib import Path
from typing import Any

from arvex.watch.office_checks import UNKNOWN, Problem
from arvex.watch.office_state import TELL_ONCE, _iso, decide_recovering, load_alarm_state
from scripts.office_queue_topup import DRY_AFTER, DRY_BELOW, QUEUE_DRY, TOPUP_IDS, Result
from scripts.office_queue_topup_pick import QUEUE_UNREADABLE, UNREADABLE_RUNS

RUNS = "unreadable_runs"


def load_topup_state(path: Path) -> dict[str, Any]:
    """The top-up's saved state with its count of unreadable runs, or a fresh one."""
    return load_alarm_state(path, TOPUP_IDS, counts=(RUNS,))


def decide_topup(done: Result, state: dict[str, Any], mode: Any,
                 now: datetime) -> tuple[list[Problem], list[str], dict[str, Any]]:
    """What to push after one run, what cleared, and the new state (with `last_run` and the count). Pure."""
    picked = done.added or done.planned
    dry = done.ready is not None and done.ready < DRY_BELOW and not picked
    # Only feeding clears it. Dry with every slot busy leaves the entry as it is: no push yet, no "back to normal".
    held = done.ready is None or (dry and done.free_slots == 0)
    result = UNKNOWN if held else Problem(QUEUE_DRY, False, done.ready) if dry else None
    unreadable = done.ready is None and done.note.startswith("unreadable")
    runs = state.get(RUNS, 0) + 1 if unreadable else 0
    stuck = Problem(QUEUE_UNREADABLE, False, runs) if runs >= UNREADABLE_RUNS else UNKNOWN if unreadable else None
    tell, recovered, new = decide_recovering({QUEUE_DRY: result, QUEUE_UNREADABLE: stuck}, state, mode, now, False,
                                             recover=True, repeat_after=TELL_ONCE,
                                             tell_after={QUEUE_DRY: DRY_AFTER})
    new["last_run"] = _iso(now)
    new[RUNS] = runs
    return tell, recovered, new
