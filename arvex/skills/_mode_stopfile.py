"""Game mode's stop file (#1922): creating `data/game.stop` ends game mode when voice and the keyboard can't reach it
(for example from the phone over remote access).

`StopFile.arm` runs when game mode goes on: it first deletes a stop file left from before, so an old one never ends
game mode straight away (one that can't be deleted turns the watch off for this time), then starts one small task
that looks for the file every `POLL_SECONDS` (well inside the 2 s the ticket allows). When it finds one it calls
`on_stop` (the same as "game mode off") and deletes the file. `disarm` ends the task when game mode goes off, so
nothing is checked while game mode is off. The file is only looked at and deleted, never read, so its content
doesn't matter.
"""

from __future__ import annotations

import asyncio
import contextlib
import logging
from collections.abc import Awaitable, Callable
from pathlib import Path

from ..config import PROJECT_ROOT

log = logging.getLogger("arvex.game_mode")

STOP_FILE = PROJECT_ROOT / "data" / "game.stop"
POLL_SECONDS = 1.0


class StopFile:
    def __init__(self, path: Path = STOP_FILE, every: float = POLL_SECONDS) -> None:
        self.path, self.every = path, every
        self._task: asyncio.Task | None = None

    def armed(self) -> bool:
        return self._task is not None and not self._task.done()

    async def arm(self, on_stop: Callable[[], Awaitable[object]]) -> None:
        """Delete an old stop file, then start watching (once; a second call while armed does nothing)."""
        if self.armed():
            return
        if not await asyncio.to_thread(self._remove):
            return  # an old file that can't go would end game mode at once; voice and Esc still end it
        if self.armed():
            return  # armed by another caller while the old file was deleted
        self._task = asyncio.get_running_loop().create_task(self._watch(on_stop), name="arvex-game-mode-stop-file")
        self._task.add_done_callback(_log_failure)

    def disarm(self) -> None:
        """Stop watching. Safe from inside `on_stop`: the watch then ends by itself once `on_stop` returns."""
        task, self._task = self._task, None
        if task is not None and task is not asyncio.current_task():
            task.cancel()

    async def _watch(self, on_stop: Callable[[], Awaitable[object]]) -> None:
        while not await asyncio.to_thread(self._exists):
            await asyncio.sleep(self.every)
        log.info("Game mode: the stop file is there, so game mode ends")
        try:
            await on_stop()
        finally:
            await asyncio.to_thread(self._remove)

    def _exists(self) -> bool:
        try:
            return self.path.is_file()
        except OSError:
            return False

    def _remove(self) -> bool:
        """True when no stop file is left."""
        try:
            self.path.unlink()
        except FileNotFoundError:
            return True
        except OSError as exc:
            log.warning("Game mode: couldn't delete the stop file %s (%s)", self.path.name, type(exc).__name__)
            return False
        log.info("Game mode: deleted the stop file %s", self.path.name)
        return True


def _log_failure(task: asyncio.Task) -> None:
    with contextlib.suppress(asyncio.CancelledError):
        if task.exception() is not None:
            log.warning("Game mode: the stop file watch failed (%s)", type(task.exception()).__name__)
