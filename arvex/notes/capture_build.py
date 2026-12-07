"""The meeting-notes mic feed and building a capture, moved out of `capture.py` (#1740).

`RouterMicSource` reuses the microphone the assistant already holds open; `build_capture` builds only the
devices wanted and opens nothing. Nothing here logs audio.
"""

from __future__ import annotations

import asyncio
import collections
from collections.abc import Callable

import numpy as np

from ..config import Settings
from .capture_base import _WANTED, AudioSource, CaptureUnavailable
from .capture_dual import DualCapture


class RouterMicSource:
    """The mic as the assistant's mic router already reads it: never opens a device.

    The router calls `push()` for each frame while notes run. At most 5 s wait here; when full, the
    oldest frame goes. `stop()` wakes a waiting `read()`, which then raises CaptureUnavailable.
    """

    def __init__(self, max_frames: int = 170) -> None:
        self._frames: collections.deque[np.ndarray] = collections.deque(maxlen=max_frames)
        self._ready = asyncio.Event()
        self._open = False

    def start(self) -> None:
        self._open = True

    def stop(self) -> None:
        self._open = False
        self._frames.clear()
        self._ready.set()

    def push(self, frame: np.ndarray) -> None:
        if not self._open:
            return
        self._frames.append(frame)
        self._ready.set()

    async def read(self) -> np.ndarray:
        while True:
            if not self._open:
                raise CaptureUnavailable("the microphone feed was closed")
            if self._frames:
                return self._frames.popleft()
            self._ready.clear()
            await self._ready.wait()


def build_capture(settings: Settings, on_notice: Callable[[str], None], mic: AudioSource | None = None,
                  source: str | None = None) -> DualCapture:
    """A capture for `source` (mic, pc or both; the configured one when None). Builds only the devices
    wanted; opens nothing.

    Pass `mic` (a RouterMicSource) to reuse the microphone the assistant already holds open.
    """
    from .sources import LoopbackSource

    source = source or settings.notes_source
    wanted = _WANTED[source]
    if "mic" not in wanted:
        mic = None
    elif mic is None:
        from ..audio import Microphone

        mic = Microphone(settings.mic_device)
    loopback = LoopbackSource(settings.notes_loopback_device) if "system" in wanted else None
    return DualCapture(source, mic, loopback, on_notice)
