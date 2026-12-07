"""Watchers: quiet checks that tell Dilshan when something is true, or that ARVEX gave up.

A watcher is a label plus an async condition. One timer loop checks every watcher when it is
due; when the condition holds, or the timeout passes, the notifier is told once and the
watcher is removed. A condition that raises or hangs counts as "not yet".

Watchers live in memory only and are lost on a restart. The loop runs only while at least one
watcher exists. The clock and sleep are injected so tests need no real time.
"""

from __future__ import annotations

import asyncio
import logging
import re
import time
from collections.abc import Awaitable, Callable
from dataclasses import dataclass, field

log = logging.getLogger(__name__)

Condition = Callable[[], Awaitable[bool]]

DEFAULT_TIMEOUT = 6 * 3600.0  # seconds
DEFAULT_MAX_WATCHERS = 10
CHECK_TIMEOUT = 5.0  # seconds one condition check may take
MAX_LABEL_CHARS = 40
MAX_SLEEP = 5.0  # the loop wakes at least this often, so a new watcher is never kept waiting long
MIN_SLEEP = 1.0


class TooManyWatchers(Exception):
    """Every watcher slot is taken."""


def spoken_span(seconds: float) -> str:
    """"less than a minute", "12 minutes", "1 hour", "2 hours" for a length of time."""
    minutes = int(seconds // 60)
    if minutes < 1:
        return "less than a minute"
    if minutes < 60:
        return f"{minutes} minute" + ("" if minutes == 1 else "s")
    hours = round(seconds / 3600)
    return f"{hours} hour" + ("" if hours == 1 else "s")


def words(text: str) -> set[str]:
    return set(re.findall(r"\w+", text.lower()))


@dataclass
class Watcher:
    label: str
    condition: Condition
    interval: float
    timeout: float
    done_text: str | Callable[[], str]
    started_at: float
    next_check: float
    warned: bool = field(default=False, repr=False)

    def done_message(self) -> str:
        return self.done_text() if callable(self.done_text) else self.done_text


class WatchList:
    def __init__(
        self,
        notify: Callable[[str], Awaitable[None]],
        max_watchers: int = DEFAULT_MAX_WATCHERS,
        timeout: float = DEFAULT_TIMEOUT,
        clock: Callable[[], float] = time.monotonic,
        sleep: Callable[[float], Awaitable[None]] = asyncio.sleep,
        check_timeout: float = CHECK_TIMEOUT,
    ) -> None:
        self._notify = notify
        self.max_watchers = max_watchers
        self.timeout = timeout
        self._clock = clock
        self._sleep = sleep
        self.check_timeout = check_timeout
        self._watchers: list[Watcher] = []  # oldest first
        self._task: asyncio.Task | None = None
        self._ticking = asyncio.Lock()  # the loop and a caller of tick() must not check the same watcher twice

    # --- changing ---------------------------------------------------------
    def add(self, label: str, condition: Condition, done_text: str | Callable[[], str],
            interval: float = 10.0, timeout: float | None = None) -> Watcher:
        """Start watching. Needs a running event loop. Raises TooManyWatchers at the cap."""
        if len(self._watchers) >= self.max_watchers:
            raise TooManyWatchers("Too many watchers.")
        now = self._clock()
        watcher = Watcher(label.strip()[:MAX_LABEL_CHARS] or "task", condition, interval,
                          self.timeout if timeout is None else timeout, done_text, now, now + interval)
        self._watchers.append(watcher)
        if self._task is None or self._task.done():
            self._task = asyncio.create_task(self._run(), name="arvex-watchers")
            self._task.add_done_callback(self._log_end)
        return watcher

    def cancel(self, target: str = "") -> Watcher | None:
        """Stop one watcher: the newest when `target` is empty, else the newest whose label shares a word."""
        wanted = words(target)
        for watcher in reversed(self._watchers):
            if not wanted or wanted & words(watcher.label):
                self._watchers.remove(watcher)
                return watcher
        return None

    def list(self) -> list[Watcher]:
        """Newest first."""
        return list(reversed(self._watchers))

    def age(self, watcher: Watcher) -> float:
        return self._clock() - watcher.started_at

    async def close(self) -> None:
        self._watchers.clear()
        task, self._task = self._task, None
        if task is not None and not task.done():
            task.cancel()
            await asyncio.gather(task, return_exceptions=True)

    # --- the loop ---------------------------------------------------------
    @staticmethod
    def _log_end(task: asyncio.Task) -> None:
        if not task.cancelled() and task.exception() is not None:
            log.error("The watcher loop stopped", exc_info=task.exception())

    async def _run(self) -> None:
        while self._watchers:
            try:
                await self.tick()
            except Exception:
                log.exception("A watcher pass failed")
            if not self._watchers:
                break
            wait = min(w.next_check for w in self._watchers) - self._clock()
            await self._sleep(min(max(wait, MIN_SLEEP), MAX_SLEEP))

    async def tick(self) -> None:
        """One pass: give up on watchers past their timeout, check the ones that are due."""
        async with self._ticking:
            await self._tick()

    async def _tick(self) -> None:
        for watcher in list(self._watchers):
            if watcher not in self._watchers:  # cancelled while an earlier alert was being sent
                continue
            now = self._clock()
            if now - watcher.started_at >= watcher.timeout:
                self._watchers.remove(watcher)  # removed before the alert, so it is sent once
                await self._say(f"I stopped watching the {watcher.label} after {spoken_span(watcher.timeout)}.")
            elif now >= watcher.next_check:
                watcher.next_check = now + watcher.interval
                if await self._met(watcher) and watcher in self._watchers:
                    self._watchers.remove(watcher)
                    await self._say(watcher.done_message())

    async def _met(self, watcher: Watcher) -> bool:
        try:
            return bool(await asyncio.wait_for(watcher.condition(), self.check_timeout))
        except asyncio.CancelledError:
            raise
        except Exception as exc:  # includes the check timing out
            if not watcher.warned:
                watcher.warned = True
                log.warning("Watching the %s: a check failed (%s); will keep trying",
                            watcher.label, type(exc).__name__)
            return False

    async def _say(self, text: str) -> None:
        try:
            await self._notify(text)
        except asyncio.CancelledError:
            raise
        except Exception:
            log.warning("A watcher alert could not be sent", exc_info=True)
