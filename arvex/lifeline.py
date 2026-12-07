"""Leave a trace in the log of how ARVEX ended, so a stop with no traceback can be explained.

ARVEX has stopped without a word in the log before (issue #651). This writes who started it
(process and parent ids), a line whenever Python itself exits (after an error too, which is
logged above it), a line when its console window is closed or
Windows logs off or shuts down, and Python's own crash report (faulthandler) to logs/crash.log.
No line at all after "ARVEX started" then means the process was killed from outside.

It also keeps how the last run ended in data/lifeline.json (#979): "running" from the start (with the crash
log's size then), "quit" when Dilshan quits (Ctrl+C, "shut down"), "closed" when its console window was closed
(#1579: not counted as Dilshan's own stop, as something else may have closed it), "shutdown" when Windows logs
off or shuts down, and "crashed" when main() ends with an unhandled error. On Windows the console handler
often never gets to run, so "running" alone proves nothing: the starter reopens ARVEX (arvex/starter.py, with
the autopilot on) only on real crash evidence: "crashed", or a "running" run whose crash log grew (Python's
own crash report). A record from before this boot of the PC never counts. After "ARVEX, stop" (the kill switch)
the record carries `voice_stop` until "resume", and after "stop the autopilot" it carries `autopilot_off` until
"start the autopilot". Any ending then counts as Dilshan's own quit, so the starter never reopens what he
stopped by voice (G#416).

Writing the record and watching the run stay here; the building blocks are in lifeline_base.py and reading how
the last run ended in lifeline_read.py (#1732). Every name that moved is imported back, so old imports work.
"""

from __future__ import annotations

import atexit
import faulthandler
import json
import logging
import os
import sys
import time
from pathlib import Path

from .config import PROJECT_ROOT
from .lifeline_base import (  # noqa: F401
    AUTOPILOT_OFF,
    CLOSED,
    CONSOLE_EVENTS,
    CRASHED,
    EVENT_EXIT,
    FATAL_START,
    HOLD_FLAGS,
    MAX_CRASH_READ,
    QUIT,
    RUNNING,
    SHUTDOWN,
    UPDATE,
    VOICE_STOP,
    WINDOWS_FATAL,
    _crash_grew,
    _read,
    boot_time,
    describe_console_event,
    fatal_report,
    pid_alive,
)
from .lifeline_read import last_exit, other_run, stopped_by_owner  # noqa: F401

log = logging.getLogger(__name__)

_kept: list = []  # the console handler and crash file must outlive this module's functions

EXIT_FILE = PROJECT_ROOT / "data" / "lifeline.json"  # tests point this at a temporary folder (conftest.py)
_exit_file: list[Path] = []  # where this run records how it ended
_updating: list[bool] = []  # non-empty once this run has handed over to the updater
_previous: list[str | None] = []  # how the run before this one ended, read before this run's record replaced it


def previous_exit() -> str | None:
    """How the run before this one ended (`last_exit`), as `watch_exit` found it; None when unknown."""
    return _previous[0] if _previous else None


def mark_update(path: Path | None = None) -> None:
    """This run is closing so the updater can update the copy: its quit is recorded as UPDATE from now on, which
    the lifeguard never restarts and never counts as a crash."""
    _updating[:] = [True]
    mark_exit(UPDATE, path)


def clear_update() -> None:
    """The hand-over to the updater failed and this run goes on: later quits are ordinary quits again."""
    _updating.clear()


def mark_exit(state: str, path: Path | None = None, **extra: object) -> None:
    """Record how this run ends (or that it is running). Never raises: a failed write is one debug line."""
    if _updating and state in (QUIT, CLOSED, SHUTDOWN):
        state = UPDATE
    target = path or (_exit_file[0] if _exit_file else None)
    if target is None:
        return
    try:
        target.parent.mkdir(parents=True, exist_ok=True)
        tmp = target.with_name(target.name + ".tmp")
        record = {"state": state, "pid": os.getpid(), "time": time.strftime("%Y-%m-%dT%H:%M:%S"), "at": time.time()}
        before = _read(target)
        if before.get("pid") == os.getpid():
            if state == QUIT and before.get("state") == CLOSED:
                record["state"] = CLOSED  # main()'s last QUIT after the window closed keeps how it really ended
            for flag in HOLD_FLAGS:  # stopped by voice this run: a crash now still isn't restarted
                if flag not in extra and before.get(flag):
                    record[flag] = True
        tmp.write_text(json.dumps({**record, **extra}), encoding="utf-8")
        os.replace(tmp, target)
    except OSError as exc:
        log.debug("Couldn't record how ARVEX ended (%s)", exc)


def mark_voice_stop(on: bool, path: Path | None = None) -> None:
    """"ARVEX, stop" (on) or "resume" (off): kept on this run's record, whatever state it has. Never raises."""
    _mark_flag(VOICE_STOP, on, path)


def mark_autopilot_off(on: bool, path: Path | None = None) -> None:
    """"Stop the autopilot" (on) or "start the autopilot" (off), by voice: the starter only reopens ARVEX after a
    crash while the autopilot is meant to be on (#979), so this run's record says it was turned off. Never raises."""
    _mark_flag(AUTOPILOT_OFF, on, path)


def _mark_flag(flag: str, on: bool, path: Path | None) -> None:
    target = path or (_exit_file[0] if _exit_file else None)
    if target is None:
        return
    record = _read(target)
    if record.get("pid") != os.getpid():
        return  # not this run's record (watch_exit hasn't written it): nothing to keep the flag on
    keep = {k: v for k, v in record.items() if k not in ("state", "pid", "time", "at")}
    keep[flag] = on
    mark_exit(str(record.get("state") or RUNNING), target, **keep)


def watch_exit(crash_file: Path, exit_file: Path | None = None) -> None:
    """Log the start now, and how ARVEX ends later. Never stops ARVEX if any part fails.

    A hard crash's report goes to `crash_file` instead of the console. `exit_file` keeps how the run ended.
    """
    log.info("ARVEX started (process %d, started by process %d)", os.getpid(), os.getppid())
    atexit.register(lambda: log.info("ARVEX is exiting (process %d)", os.getpid()))
    target = exit_file or EXIT_FILE
    if (other := other_run(target)) is not None:
        _exit_file.clear()  # a second copy: the running one's record and crash log stay as they are
        _previous[:] = [RUNNING]  # the other run hasn't ended: never an attended start under the lifeguard (#1719)
        log.warning("Another ARVEX (process %d) is already running; this one leaves its records alone.", other)
        return
    _exit_file[:] = [target]
    _previous[:] = [last_exit(target, crash_file)]  # so a lifeguard restart can leave the desk alone (#1719)
    try:
        crash_file.parent.mkdir(parents=True, exist_ok=True)
        stream = open(crash_file, "a", encoding="utf-8")  # noqa: SIM115 - kept open for faulthandler
        stream.write(f"--- ARVEX process {os.getpid()} started {time.strftime('%Y-%m-%d %H:%M:%S')} ---\n")
        stream.flush()
        faulthandler.enable(stream)
        _kept.append(stream)
    except OSError as exc:
        log.debug("Couldn't open the crash log (%s)", exc)
    try:
        crash_size = crash_file.stat().st_size  # after this run's header: growth means a hard crash
    except OSError:
        crash_size = -1
    mark_exit(RUNNING, crash_size=crash_size)
    if sys.platform == "win32":
        _watch_console()


def _watch_console() -> None:
    try:
        import ctypes
        from ctypes import wintypes

        @ctypes.WINFUNCTYPE(wintypes.BOOL, wintypes.DWORD)
        def handler(kind: int) -> bool:
            if kind in EVENT_EXIT:  # first: Windows may end the process before the log line lands
                mark_exit(EVENT_EXIT[kind])
            log.warning("ARVEX is stopping: %s (process %d)", describe_console_event(kind), os.getpid())
            for each in logging.getLogger().handlers:
                each.flush()
            return False  # let Windows carry on as usual

        if ctypes.windll.kernel32.SetConsoleCtrlHandler(handler, True):
            _kept.append(handler)
    except (AttributeError, OSError) as exc:
        log.debug("Couldn't watch the console window (%s)", exc)
