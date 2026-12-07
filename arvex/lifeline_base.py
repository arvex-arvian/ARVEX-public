"""The building blocks of `lifeline.py`: how a run can end, the record reader, crash evidence and process checks.

Moved out of `lifeline.py` (#1732); `arvex.lifeline` imports every name here back, so old imports work.

Two things kept this from being trusted (G#694). The crash log only counts when the lines it gained are a real
fatal report: "Fatal Python error", or a Windows fatal exception with an error code. faulthandler on Windows
also writes first-chance exceptions that were caught (a C++ or COM exception, "code 0xe06d7363"), and another
run's start line, and neither is a crash. And a second ARVEX opened while one runs (it then stops with "Is
ARVEX already running?") used to write its own record over the running one's: now it leaves the record and
the crash log alone.
"""

from __future__ import annotations

import json
import os
import sys
import time
from pathlib import Path

# Windows console events (SetConsoleCtrlHandler).
CONSOLE_EVENTS = {0: "Ctrl+C", 1: "Ctrl+Break", 2: "its console window was closed",
                  5: "Windows is logging off", 6: "Windows is shutting down"}

RUNNING, QUIT, CLOSED, SHUTDOWN, CRASHED = "running", "quit", "closed", "shutdown", "crashed"
UPDATE = "update"  # ARVEX closed itself so arvex/updater.py can update the copy (#1304); never a crash
# How each console event ends ARVEX: Dilshan's own quit, a closed window, or Windows going away.
EVENT_EXIT = {0: QUIT, 1: QUIT, 2: CLOSED, 5: SHUTDOWN, 6: SHUTDOWN}
VOICE_STOP, AUTOPILOT_OFF = "voice_stop", "autopilot_off"
HOLD_FLAGS = (VOICE_STOP, AUTOPILOT_OFF)  # set by voice this run; any ending then counts as Dilshan's quit


def boot_time() -> float:
    """When this PC last started, as a Unix time (the monotonic clock counts from boot on Windows and Linux)."""
    return time.time() - time.monotonic()


def _read(path: Path) -> dict:
    try:
        record = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}
    return record if isinstance(record, dict) else {}


FATAL_START = "Fatal Python error:"
WINDOWS_FATAL = "Windows fatal exception:"
MAX_CRASH_READ = 256 * 1024  # bytes of new crash log looked at


def fatal_report(text: str) -> bool:
    """Whether crash log lines hold a real fatal report, not a caught first-chance exception or a start line."""
    for line in text.splitlines():
        line = line.strip()
        if line.startswith(FATAL_START):
            return True
        if line.startswith(WINDOWS_FATAL):
            what = line[len(WINDOWS_FATAL):].strip().lower()
            if not what.startswith("code "):
                return True  # a named one: access violation, stack overflow, in page error, ...
            try:
                code = int(what[5:].split()[0], 16)
            except (ValueError, IndexError):
                continue
            if code >> 28 == 0xC:  # a system error (NTSTATUS severity "error"); 0xE... and 0x8... are caught ones
                return True
    return False


def _crash_grew(crash_file: Path, since: int) -> bool:
    try:
        with crash_file.open("rb") as f:
            f.seek(since)
            added = f.read(MAX_CRASH_READ)
    except OSError:
        return False
    return fatal_report(added.decode("utf-8", "replace"))


def pid_alive(pid: int) -> bool:
    """Whether a process with this id is running now. Never raises; unknown counts as not running."""
    if pid <= 0 or pid == os.getpid():
        return False
    if sys.platform == "win32":  # pragma: no cover  (Windows only; os.kill there would end the process)
        try:
            import ctypes

            kernel32 = ctypes.windll.kernel32  # type: ignore[attr-defined]
            handle = kernel32.OpenProcess(0x1000, False, pid)  # PROCESS_QUERY_LIMITED_INFORMATION
            if not handle:
                return False
            try:
                code = ctypes.c_ulong()
                return bool(kernel32.GetExitCodeProcess(handle, ctypes.byref(code))) and code.value == 259
            finally:
                kernel32.CloseHandle(handle)
        except (AttributeError, OSError):
            return False
    try:
        os.kill(pid, 0)
    except PermissionError:
        return True
    except OSError:
        return False
    return True


def describe_console_event(kind: int) -> str:
    return CONSOLE_EVENTS.get(kind, f"console event {kind}")
