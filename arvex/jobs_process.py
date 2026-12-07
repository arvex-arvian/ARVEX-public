"""Stopping a job's process and everything it started, split out of `arvex/jobs.py` (#1731).

`from arvex.jobs import _signal, _signal_tree` keeps working (workbrain and the tests use them).
"""

from __future__ import annotations

import asyncio
import contextlib
import os

from .jobs_model import KILL_GRACE_SECONDS


async def _stop_process(proc: asyncio.subprocess.Process) -> None:
    """Stop a process and its children, then reap it so nothing is left behind."""
    if proc.returncode is None:
        _signal(proc, kill=False)
        try:
            await asyncio.wait_for(proc.wait(), KILL_GRACE_SECONDS)
        except asyncio.TimeoutError:  # not the builtin TimeoutError until Python 3.11
            _signal(proc, kill=True)
    with contextlib.suppress(Exception):
        await asyncio.wait_for(proc.wait(), KILL_GRACE_SECONDS)


def _signal(proc: asyncio.subprocess.Process, kill: bool) -> None:
    with contextlib.suppress(ProcessLookupError, PermissionError, OSError):
        if os.name != "nt":
            import signal

            os.killpg(proc.pid, signal.SIGKILL if kill else signal.SIGTERM)
        else:
            _signal_tree(proc.pid, kill)


def _signal_tree(pid: int, kill: bool, psutil_module=None) -> None:
    """Windows: stop a process and everything it started (npm.cmd and powershell leave children behind)."""
    if psutil_module is None:
        import psutil as psutil_module  # lazy: only needed on Windows
    psutil = psutil_module
    try:
        root = psutil.Process(pid)
        procs = [*root.children(recursive=True), root]
    except psutil.Error:
        return
    for p in procs:
        with contextlib.suppress(psutil.Error, OSError):
            p.kill() if kill else p.terminate()
