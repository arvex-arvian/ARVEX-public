"""Background tasks of the room show: named, and a failure is logged by its type only."""

from __future__ import annotations

import asyncio
import logging
from collections.abc import Coroutine
from typing import Any

log = logging.getLogger("arvex.room_show")
_running: set[asyncio.Task] = set()  # a task nobody holds could be collected before it ends


def logged(coro: Coroutine[Any, Any, None], what: str) -> asyncio.Task:
    try:
        task = asyncio.get_running_loop().create_task(coro, name=f"arvex-room-show-{what}")
    except RuntimeError:
        coro.close()
        raise
    _running.add(task)
    task.add_done_callback(_running.discard)
    task.add_done_callback(log_failure)
    return task


def log_failure(task: asyncio.Task) -> None:
    if not task.cancelled() and task.exception() is not None:
        log.error("Room show failed (%s)", type(task.exception()).__name__)
