"""The follower's background tasks: a failure is logged by its type only, and never stops the rest."""

from __future__ import annotations

import asyncio
import logging
from collections.abc import Coroutine
from typing import Any

log = logging.getLogger("arvex.room_show")


def spawn(coro: Coroutine[Any, Any, None]) -> asyncio.Task:
    task = asyncio.create_task(coro, name="arvex-room-show-follow")
    task.add_done_callback(_log_failure)
    return task


def _log_failure(task: asyncio.Task) -> None:
    if not task.cancelled() and task.exception() is not None:
        log.warning("Room show: a leader show failed here (%s)", type(task.exception()).__name__)
