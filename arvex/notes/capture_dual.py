"""`DualCapture`: the mic and the PC's sound, mixed to mono 16 kHz float32 in memory. Moved out of `capture.py`
(#1740).

It opens only the sources asked for, only on `start()` (call it after a confirmed start), and closes every one
on `stop()`. Audio stays in memory. Nothing here logs audio.
"""

from __future__ import annotations

import asyncio
import collections
import contextlib
import logging
from collections.abc import AsyncIterator, Callable

import numpy as np

from .capture_base import (
    _END,
    _NOTICE_KEY,
    _WANTED,
    MAX_BUFFERED_FRAMES,
    STALL_FRAMES,
    AudioSource,
    CaptureUnavailable,
    Source,
    mix_frames,
)
from .messages import NOTHING_TO_HEAR, NOTICES

log = logging.getLogger("arvex.notes.capture")  # the same logger name as before the split


class DualCapture:
    """Reads the wanted sources, tells the user once if one is missing, and mixes what is there.

    `source` is "mic", "pc" or "both". `mic` and `loopback` are the devices (None = not available);
    the one not wanted is never opened. `sources` is what is live now. Use either `frames()` or
    `mixed()` (one consumer). The assistant already holds the microphone open for the wake word, so it
    passes a `RouterMicSource` as `mic` and the device is opened once.
    """

    def __init__(
        self,
        source: str,
        mic: AudioSource | None,
        loopback: AudioSource | None,
        on_notice: Callable[[str], None],
    ) -> None:
        if source not in _WANTED:
            raise ValueError(f"source must be mic, pc or both, got {source!r}")
        self.source = source
        self._wanted = _WANTED[source]
        self._devices: dict[Source, AudioSource | None] = {"mic": mic, "system": loopback}
        self._on_notice = on_notice
        self._live: dict[Source, AudioSource] = {}
        self._queue: asyncio.Queue | None = None
        self._tasks: list[asyncio.Task] = []
        self._reopened: set[Source] = set()
        self._noticed: set[str] = set()
        self._started = False

    @property
    def sources(self) -> frozenset[Source]:
        return frozenset(self._live)

    def start(self) -> None:
        """Open the wanted sources. Raises CaptureUnavailable, with nothing left open, if none opens."""
        if self._started:
            return
        self._queue = asyncio.Queue(maxsize=1000)
        for name in self._wanted:
            device = self._devices[name]
            if device is None:
                log.warning("Meeting notes: no %s device available", name)
                continue
            try:
                device.start()
            except Exception as exc:
                log.warning("Meeting notes: couldn't open the %s device: %s", name, exc)
                with contextlib.suppress(Exception):
                    device.stop()
                continue
            self._live[name] = device
        if not self._live:
            self.stop()
            raise CaptureUnavailable(NOTHING_TO_HEAR)
        self._started = True
        for name in self._wanted:
            if name not in self._live and len(self._wanted) > 1:
                self._notice(f"{_NOTICE_KEY[name]}_missing")
        self._tasks = [asyncio.get_running_loop().create_task(self._pump(name)) for name in self._live]
        log.info("Meeting notes listening to: %s", ", ".join(sorted(self._live)))

    def stop(self) -> None:
        """Close everything. Safe to call twice, and after a crash."""
        was_started, self._started = self._started, False
        for task in self._tasks:
            task.cancel()
        self._tasks = []
        for name in self._wanted:  # a source that wasn't asked for was never opened, so it isn't touched
            device = self._devices[name]
            if device is not None:
                with contextlib.suppress(Exception):
                    device.stop()
        self._live = {}
        if was_started:
            self._end()

    async def frames(self) -> AsyncIterator[tuple[Source, np.ndarray]]:
        """(source, frame) in arrival order, until the capture stops or every source is lost."""
        if self._queue is None:
            raise RuntimeError("start() the capture first")
        while True:
            item = await self._queue.get()
            if item is _END:
                return
            yield item

    async def mixed(self) -> AsyncIterator[np.ndarray]:
        """One mono frame at a time, mixed by frame count. A source that has gone quiet isn't waited for."""
        buffers: dict[Source, collections.deque[np.ndarray]] = {
            name: collections.deque(maxlen=MAX_BUFFERED_FRAMES) for name in _WANTED["both"]}
        async for name, frame in self.frames():
            buffers[name].append(frame)
            live = [n for n in buffers if n in self._live]
            for n in buffers:
                if n not in live:
                    buffers[n].clear()
            ready = [n for n in live if buffers[n]]
            stalled = any(len(buffers[n]) >= STALL_FRAMES for n in live)
            if ready and (len(ready) == len(live) or stalled):
                yield mix_frames([buffers[n].popleft() for n in ready])

    # --- internals ---------------------------------------------------

    def _notice(self, cause: str) -> None:
        if cause in self._noticed:
            return
        self._noticed.add(cause)
        try:
            self._on_notice(NOTICES[cause])
        except Exception:
            log.exception("Meeting notes notice failed")

    def _end(self) -> None:
        if self._queue is not None:
            if self._queue.full():
                self._queue.get_nowait()
            self._queue.put_nowait(_END)

    def _reopen(self, name: Source) -> bool:
        """One reopen attempt per source per session."""
        if name in self._reopened:
            return False
        self._reopened.add(name)
        device = self._live[name]
        try:
            device.stop()
            device.start()
        except Exception as exc:
            log.warning("Meeting notes: couldn't reopen the %s device: %s", name, exc)
            return False
        return True

    async def _pump(self, name: Source) -> None:
        device = self._live[name]
        while True:
            try:
                frame = await device.read()
            except asyncio.CancelledError:
                raise
            except Exception as exc:
                log.warning("Meeting notes: the %s device failed: %s", name, exc)
                if self._reopen(name):
                    continue
                self._drop(name)
                return
            if self._queue.full():
                self._queue.get_nowait()  # a stuck consumer must not grow memory
            self._queue.put_nowait((name, frame))

    def _drop(self, name: Source) -> None:
        device = self._live.pop(name, None)
        if device is not None:
            with contextlib.suppress(Exception):
                device.stop()
        self._notice(f"{_NOTICE_KEY[name]}_lost")
        if not self._live:
            self._end()
