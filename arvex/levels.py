"""The live levels feed for HQ's WATCH chart (#923): five numbers and a state, about 20 times a second.

Numbers only, never audio or words. The mic router calls `note()` for each frame while someone watches; a ticker
builds one frame every `interval` and hands it to each watcher's own sender, which keeps only the newest frame. A
client that stops reading is dropped after `send_timeout`, and nothing it does can hold up the mic loop or another
watcher. Everything here runs on the event loop, so it needs no lock.
"""

from __future__ import annotations

import asyncio
import contextlib
import json
import logging
import math
import time
from collections.abc import Callable
from dataclasses import dataclass, field
from typing import Any

import numpy as np

from .hub import IDLE, LISTENING, NOTES, SLEEPING, SPEAKING, THINKING
from .levels_theme import ThemeWatchers

log = logging.getLogger(__name__)

STATES = (IDLE, LISTENING, THINKING, SPEAKING)
# The face's states that the chart has no colour of its own for
STATE_ALIASES = {SLEEPING: IDLE, NOTES: LISTENING}
FRAME_KEYS = ("t", "mic", "echo", "threshold", "room", "state")
SEND_SECONDS = 0.05  # 30 ms mic frames read every 50 ms: about 20 frames a second
SEND_TIMEOUT = 0.25  # a watcher that can't take a frame this fast is dropped
MAX_WATCHERS = 4

Readings = Callable[[], tuple[float, float, float]]  # (echo, threshold, room), set by the assistant


def chart_state(state: str) -> str:
    """The face's state as one of the chart's four; anything unknown counts as idle."""
    state = STATE_ALIASES.get(state, state)
    return state if state in STATES else IDLE


def _level(value: float) -> float:
    value = float(value)
    return round(value, 4) if math.isfinite(value) else 0.0  # NaN isn't JSON


@dataclass(eq=False)
class _Watcher:
    ws: Any  # an aiohttp WebSocketResponse, or anything with `closed` and `send_str`
    drop: Callable[[], None]
    ready: asyncio.Event = field(default_factory=asyncio.Event)
    frame: str = ""
    task: asyncio.Task | None = None


class LevelFeed:
    def __init__(self, readings: Readings | None = None, state: Callable[[], str] = lambda: IDLE,
                 clock: Callable[[], float] = time.time, interval: float = SEND_SECONDS,
                 send_timeout: float = SEND_TIMEOUT, max_watchers: int = MAX_WATCHERS) -> None:
        self.readings = readings
        self.state = state
        self._clock = clock
        self.interval = interval
        self.send_timeout = send_timeout
        self.max_watchers = max_watchers
        self._peak = 0.0  # the loudest frame RMS since the last frame was built
        self._watchers: list[_Watcher] = []
        self._ticker: asyncio.Task | None = None
        self._readings_failed = False
        self.theme = ThemeWatchers()  # HQ's theme-only watchers (/levels?only=theme, #1239): never level frames

    @property
    def active(self) -> bool:
        """True only while someone watches: the mic router does nothing for the feed otherwise."""
        return bool(self._watchers)

    @property
    def full(self) -> bool:
        return len(self._watchers) >= self.max_watchers

    def note(self, frame: np.ndarray) -> None:
        """One mic frame (what barge-in judges, after echo cancelling). Keeps only its RMS, never the audio."""
        samples = np.asarray(frame, dtype=np.float32).reshape(-1)
        if samples.size:
            self._peak = max(self._peak, float(np.sqrt(np.mean(samples * samples))))

    def take(self) -> dict[str, float | str]:
        """The next frame, and start a new window. `mic` is 0 when no unmuted frame came in since the last one."""
        mic, self._peak = self._peak, 0.0
        echo = threshold = room = 0.0
        if self.readings is not None:
            try:
                echo, threshold, room = self.readings()
            except Exception:  # a reading must never end the feed
                if not self._readings_failed:
                    self._readings_failed = True
                    log.warning("Couldn't read the levels for the live chart", exc_info=True)
        return {"t": round(self._clock(), 3), "mic": _level(mic), "echo": _level(echo),
                "threshold": _level(threshold), "room": _level(room), "state": chart_state(self.state())}

    def add(self, ws: Any, drop: Callable[[], None]) -> bool:
        """Start sending to `ws`. `drop` is called (once) if it stops taking frames. False when the feed is full."""
        if self.full:
            return False
        watcher = _Watcher(ws, drop)
        watcher.task = asyncio.create_task(self._send(watcher), name="arvex-levels-send")
        watcher.task.add_done_callback(self._task_done)
        self._watchers.append(watcher)
        if self._ticker is None or self._ticker.done():
            self._peak = 0.0  # nothing heard before anyone watched counts
            self._ticker = asyncio.create_task(self._tick(), name="arvex-levels")
            self._ticker.add_done_callback(self._task_done)
        return True

    async def remove(self, ws: Any) -> None:
        for watcher in [w for w in self._watchers if w.ws is ws]:
            await self._forget(watcher)

    async def close(self) -> None:
        """On shutdown: stop the ticker and every sender."""
        for watcher in list(self._watchers):
            await self._forget(watcher)
        if self._ticker is not None:
            self._ticker.cancel()
            with contextlib.suppress(asyncio.CancelledError):
                await self._ticker

    async def _forget(self, watcher: _Watcher) -> None:
        if watcher in self._watchers:
            self._watchers.remove(watcher)
        task = watcher.task
        if task is not None and task is not asyncio.current_task():
            task.cancel()
            with contextlib.suppress(asyncio.CancelledError):
                await task

    async def _tick(self) -> None:
        while self._watchers:
            text = json.dumps(self.take())
            for watcher in self._watchers:
                watcher.frame = text  # the newest only: a frame not yet sent is replaced, never queued
                watcher.ready.set()
            await asyncio.sleep(self.interval)

    async def _send(self, watcher: _Watcher) -> None:
        try:
            # Not `while True`: before 3.12, wait_for can swallow the cancel `_forget` sends if the send has just
            # finished, and the sender would then wait for a frame forever while `_forget` waits on it
            while watcher in self._watchers:
                await watcher.ready.wait()
                watcher.ready.clear()
                if watcher.ws.closed:
                    break  # nothing goes to a closed socket
                try:
                    await asyncio.wait_for(watcher.ws.send_str(watcher.frame), self.send_timeout)
                except (asyncio.TimeoutError, ConnectionError, RuntimeError):
                    log.debug("Dropped a live levels watcher that stopped taking frames")
                    break
        finally:  # whatever ended the loop, the watcher gives its place back
            if watcher in self._watchers:
                self._watchers.remove(watcher)
                watcher.drop()

    @staticmethod
    def _task_done(task: asyncio.Task) -> None:
        if not task.cancelled() and task.exception() is not None:
            log.error("The live levels feed failed", exc_info=task.exception())
