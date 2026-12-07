"""The scene browser's process priority on Windows (#1114), moved out of `scenes.py` (#1768).

`scenes.py` imports every name back, so `from arvex.youtube.scenes import X` keeps working.
"""

from __future__ import annotations

import os
from typing import Any

BELOW_NORMAL_PRIORITY_CLASS = 0x00004000


def child_pids(psutil_module: Any = None) -> frozenset[int]:
    """The pids of every process under this one right now (Windows; empty elsewhere). Taken before the browser
    starts, so `lower_priority` leaves the face window, ARVEX's own Chrome and other jobs' processes alone."""
    if os.name != "nt" and psutil_module is None:
        return frozenset()
    if psutil_module is None:
        import psutil as psutil_module
    try:
        return frozenset(p.pid for p in psutil_module.Process().children(recursive=True))
    except psutil_module.Error:
        return frozenset()


def lower_priority(psutil_module: Any = None, skip: frozenset[int] = frozenset()) -> int:
    """Windows: put the processes started since `skip` was taken (the browser) below normal priority. Best effort;
    returns how many."""
    if os.name != "nt" and psutil_module is None:
        return 0
    if psutil_module is None:
        import psutil as psutil_module
    changed = 0
    try:
        children = psutil_module.Process().children(recursive=True)
    except psutil_module.Error:
        return 0
    for child in children:
        if child.pid in skip:
            continue
        try:
            child.nice(BELOW_NORMAL_PRIORITY_CLASS)
            changed += 1
        except (psutil_module.Error, OSError):
            continue
    return changed
