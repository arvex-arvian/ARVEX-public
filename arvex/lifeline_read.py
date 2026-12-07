"""Reading how the last run ended: another running copy, the last exit, and whether Dilshan stopped it himself.

Moved out of `lifeline.py` (#1732); `arvex.lifeline` imports every name here back, so old imports work. The
record file, its reader and the process check are looked up on `arvex.lifeline` at each call, so code and tests
that patch them there (`EXIT_FILE`, `_read`, `pid_alive`) still reach these functions.
"""

from __future__ import annotations

import json
from pathlib import Path

from .lifeline_base import CLOSED, CRASHED, HOLD_FLAGS, QUIT, RUNNING, SHUTDOWN, UPDATE, _crash_grew, boot_time


def other_run(path: Path, booted: float | None = None) -> int | None:
    """The process id of another ARVEX that is running now and owns the record, or None."""
    from . import lifeline

    record = lifeline._read(path)
    try:
        pid, at = int(record.get("pid") or 0), float(record.get("at") or 0)
    except (TypeError, ValueError):
        return None
    if record.get("state") != RUNNING or at < (boot_time() if booted is None else booted):
        return None
    return pid if lifeline.pid_alive(pid) else None


def last_exit(path: Path | None = None, crash_file: Path | None = None, booted: float | None = None) -> str | None:
    """How the last run ended, as far as restarting goes: CRASHED only on real evidence (an unhandled error, or
    the crash log growing during the run), QUIT or SHUTDOWN, RUNNING when nothing shows a crash (still running,
    killed, or a console close Windows didn't report), or None when unknown or from before this boot."""
    from . import lifeline

    try:
        record = json.loads((path or lifeline.EXIT_FILE).read_text(encoding="utf-8"))
        state = record.get("state")
        at = float(record.get("at") or 0)
    except (OSError, ValueError, TypeError, AttributeError):
        return None
    if state not in (RUNNING, QUIT, CLOSED, SHUTDOWN, CRASHED, UPDATE):
        return None
    if at < (boot_time() if booted is None else booted):
        # From before this boot: unknown, except a stop he chose by voice, which holds across a reboot.
        held = state == QUIT or any(record.get(flag) is True for flag in HOLD_FLAGS)
        return QUIT if held else None
    if any(record.get(flag) is True for flag in HOLD_FLAGS):
        return QUIT  # stopped by voice (ARVEX or the autopilot): whatever happened after, it stays closed
    if state == RUNNING and crash_file is not None:
        try:
            since = int(record.get("crash_size", -1))
        except (ValueError, TypeError):
            since = -1
        if since >= 0 and _crash_grew(crash_file, since):
            return CRASHED
    return state


def stopped_by_owner(path: Path | None = None, booted: float | None = None, any_boot: bool = False) -> bool:
    """Whether Dilshan stopped the last run himself (#1579): a quit (not a start-up error), a Windows shutdown, or
    a run he stopped by voice. Anything else counts as down: still "running" (killed, or a close Windows didn't
    report), "closed", "crashed", "update", no record or a broken one. A record from before this boot of the PC
    counts only with `any_boot` (he quit, then shut the PC down). Never raises."""
    from . import lifeline

    record = lifeline._read(path or lifeline.EXIT_FILE)
    try:
        at = float(record.get("at") or 0)
    except (TypeError, ValueError):
        return False
    if not any_boot and at < (boot_time() if booted is None else booted):
        return False
    if any(record.get(flag) is True for flag in HOLD_FLAGS):
        return True
    state = record.get("state")
    return state == SHUTDOWN or (state == QUIT and record.get("startup_error") is not True)
