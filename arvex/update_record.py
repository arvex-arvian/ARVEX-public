"""The update record and the idle gate (#1304), split out of `arvex/update.py` (#1731).

Only stdlib, like `update.py`: the out-of-process step (arvex/updater.py) imports it while ARVEX is closed.
`from arvex.update import X` keeps working for every name here.
"""

from __future__ import annotations

import json
import logging
import os
import sys
import time
from collections.abc import Callable
from pathlib import Path

from .update_types import UpdateStatus

log = logging.getLogger("arvex.update")  # the same logger name as before the split

STATUS_FILE = "update_status.json"
IDLE_SECONDS = 600.0  # nothing busy for this long before an automatic update


# -- the small record the updater, the skill and the self-check share (numbers, shas and codes only)

def status_path(data_dir: Path) -> Path:
    return data_dir / STATUS_FILE


def read_record(data_dir: Path) -> dict:
    try:
        record = json.loads(status_path(data_dir).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}
    return record if isinstance(record, dict) else {}


def write_record(data_dir: Path, **fields: object) -> None:
    """Merge `fields` into the record. A failed write is a log line, never an error."""
    try:
        data_dir.mkdir(parents=True, exist_ok=True)
        record = {**read_record(data_dir), **fields}
        tmp = status_path(data_dir).with_name(STATUS_FILE + ".tmp")
        tmp.write_text(json.dumps(record), encoding="utf-8")
        os.replace(tmp, status_path(data_dir))
    except OSError as exc:
        log.warning("Couldn't save the update record (%s)", type(exc).__name__)


def last_attempt(data_dir: Path) -> dict:
    last = read_record(data_dir).get("last")
    return last if isinstance(last, dict) else {}


def already_failed(data_dir: Path, status_: UpdateStatus) -> bool:
    """True when the last attempt from this very commit to this very target did not update: don't try (and
    restart ARVEX) again until something changes."""
    last = last_attempt(data_dir)
    return bool(status_.head and status_.target and last.get("from") == status_.head
                and last.get("to") == status_.target and last.get("result") != "updated")


# -- the idle gate

class IdleGate:
    """ARVEX counts as idle for an automatic update after it has been idle for `seconds` without a break."""

    def __init__(self, clock: Callable[[], float] = time.monotonic, seconds: float = IDLE_SECONDS) -> None:
        self.clock = clock
        self.seconds = seconds
        self._since: float | None = None

    def observe(self, idle_now: bool) -> bool:
        """Feed one look; True when it has now been idle long enough."""
        if not idle_now:
            self._since = None
            return False
        if self._since is None:
            self._since = self.clock()
        return self.clock() - self._since >= self.seconds


def is_idle(assistant: object, hub: object, *, check_face: bool = True) -> bool:
    """Whether nothing is going on right now: not listening, thinking or speaking (`check_face`), no notes, no
    confirm prompt, no job, no autopilot routine. Anything it can't read counts as busy."""
    try:
        if check_face and getattr(hub, "state", None) not in ("idle", "sleeping"):
            return False
        if getattr(hub, "notes_active", False):
            return False
        if getattr(getattr(assistant, "confirmer", None), "pending", False):
            return False
        jobs = getattr(assistant, "jobs", None)
        if jobs is not None and jobs.running():
            return False
        for skill in getattr(assistant, "skills", []) or []:
            routine = getattr(skill, "routine", None)
            if routine is not None and callable(getattr(routine, "running", None)) and routine.running() is not None:
                return False
        return True
    except Exception:  # noqa: BLE001 - unreadable means busy
        return False


def venv_python(root: Path) -> Path:
    """The Python of this copy's own .venv (scripts\\run.bat uses it); the running one elsewhere."""
    candidate = root / ".venv" / "Scripts" / "python.exe"
    return candidate if candidate.exists() else Path(sys.executable)
