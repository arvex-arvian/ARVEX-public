"""What a watcher can wait for. Neither needs the network or a shell."""

from __future__ import annotations

import asyncio
import os
import time
from collections.abc import Callable
from pathlib import Path

from ..jobs import RUNNING, JobManager
from . import Condition, spoken_span

PARTIAL_SUFFIXES = (".crdownload", ".part", ".partial", ".tmp")
STABLE_CHECKS = 2  # checks in a row with the newest file unchanged


def job_done(jobs: JobManager, job_id: str) -> Condition:
    """True once the job is no longer running (or has been dropped from the job list)."""

    async def check() -> bool:
        job = jobs.get(job_id)
        return job is None or job.status != RUNNING

    return check


def job_done_text(jobs: JobManager, job_id: str, label: str) -> Callable[[], str]:
    """What to say when the job ends: a failed or cancelled job is never reported as finished."""

    def text() -> str:
        job = jobs.get(job_id)
        status = job.status if job is not None else "finished"
        verb = {"failed": "failed", "cancelled": "was cancelled", "timed out": "timed out"}.get(status, "has finished")
        return f"The {label} {verb}."

    return text


Entry = tuple[str, int, int]  # (name, size, mtime in ns)


def _scan(folder: Path) -> tuple[bool, frozenset[Entry]]:
    """(a partial download is present, every file's (name, size, mtime)) for the top level only."""
    partial = False
    files: set[Entry] = set()
    with os.scandir(folder) as entries:
        for entry in entries:
            try:
                if not entry.is_file():
                    continue
                if entry.name.lower().endswith(PARTIAL_SUFFIXES):
                    partial = True
                info = entry.stat()
            except OSError:  # locked or just removed: not a reason to stop
                continue
            files.add((entry.name, info.st_size, info.st_mtime_ns))
    return partial, frozenset(files)


def download_done(folder: Path, stable_checks: int = STABLE_CHECKS) -> Condition:
    """True when no partial file is left and the files that appeared or changed stopped changing.

    Any new or changed file counts, whatever its timestamp (a browser may keep the server's date).
    A folder that can't be read raises, which the watcher counts as "not yet".
    """
    state: dict = {"base": None, "active": False, "seen": None, "stable": 0}

    async def check() -> bool:
        partial, files = await asyncio.to_thread(_scan, folder)  # a OneDrive folder can block
        if state["base"] is None:
            state["base"] = files
        fresh = files - state["base"]
        # Only a download that began after we started counts: a partial file, or a new or changed file.
        if partial or fresh:
            state["active"] = True
        if partial or not state["active"]:
            state["stable"] = 0
        elif fresh == state["seen"]:
            state["stable"] += 1
        else:
            state["stable"] = 0
        state["seen"] = fresh
        return state["stable"] >= stable_checks

    return check


# --- programs --------------------------------------------------------------
# One running process: (pid, name, start time in epoch seconds, or None when Windows won't say).
Proc = tuple[int, str, float | None]
ProcessLister = Callable[[], list[Proc]]


def _bare(name: str) -> str:
    n = name.strip().lower()
    return n[:-4] if n.endswith(".exe") else n


def process_label(name: str) -> str:
    """What is said aloud for a process: "Blender" for "blender.exe". Never a path."""
    return _bare(name).capitalize()


def list_processes() -> list[Proc]:
    """Every process we may see, read-only. One that vanished or is off limits is skipped."""
    import psutil  # lazy: tests use a fake list

    found: list[Proc] = []
    for proc in psutil.process_iter(["pid", "name", "create_time"]):
        try:
            info = proc.info
            if info.get("name"):  # AccessDenied on a field leaves it None
                found.append((info["pid"], info["name"], info.get("create_time")))
        except (psutil.Error, OSError):
            continue
    return found


def _matching(procs: list[Proc], name: str) -> list[Proc]:
    wanted = _bare(name)
    return [p for p in procs if wanted and _bare(p[1]) == wanted]


async def find_processes(name: str, lister: ProcessLister = list_processes) -> list[Proc]:
    """The running processes called `name` (case-insensitive, `.exe` optional)."""
    return _matching(await asyncio.to_thread(lister), name)


def process_done(name: str, found: list[Proc], lister: ProcessLister = list_processes,
                 now: Callable[[], float] = time.time) -> tuple[Condition, Callable[[], str]]:
    """(condition, alert text): true once none of the `found` processes are alive any more.

    A process is told apart by pid and start time, so a later one with the same name (or a reused
    pid) never keeps the watcher alive. A list that can't be read raises, which counts as "not yet".
    """
    label = process_label(found[0][1] if found else name)
    starts = [p[2] for p in found if p[2] is not None]
    first = min(starts) if starts else now()
    ours = {(p[0], p[2]) for p in found}
    ended: list[float] = []

    async def check() -> bool:
        current = await asyncio.to_thread(lister)
        alive = any((p[0], p[2]) in ours for p in _matching(current, name))
        if not alive and not ended:
            ended.append(now())
        return not alive

    def text() -> str:
        end = ended[0] if ended else now()
        return f"{label} has finished, after {spoken_span(max(0.0, end - first))}."

    return check, text
