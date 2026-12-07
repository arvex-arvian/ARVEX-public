"""The start-up wake show waits for ARVEX's windows (#1982). The wait belongs to the room show, so a stop said meanwhile
keeps the desk where it is and a sleep said meanwhile ends it."""

from __future__ import annotations

import asyncio
from collections.abc import Awaitable, Callable


class StartLater:
    _pending: asyncio.Task | None = None
    _start_desk = False

    def start_later(self, wait: Callable[[Callable[[], object]], Awaitable[None]], desk: bool) -> asyncio.Task:
        """`wait(start)` calls `start` once the windows are up; the start-up show then plays."""
        self._start_desk = desk

        async def run() -> None:
            await wait(lambda: self.wake("start", self._start_desk))  # type: ignore[attr-defined]

        self._pending = asyncio.create_task(run(), name="arvex-start-show")
        return self._pending

    def no_start_desk(self) -> None:
        """A stop or a desk command came first: the start-up show won't move the desk."""
        self._start_desk = False

    def cancel_start(self) -> None:
        pending, self._pending = self._pending, None
        if pending is not None and not pending.done() and pending is not asyncio.current_task():
            pending.cancel()
