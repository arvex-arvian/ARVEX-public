"""Shared pieces of meeting-notes capture, moved out of `capture.py` (#1740).

The source names, limits, the `AudioSource` shape every device follows, `CaptureUnavailable` and the mixer.
Nothing here logs audio.
"""

from __future__ import annotations

from typing import Literal, Protocol

import numpy as np

from ..config import PROJECT_ROOT

Source = Literal["mic", "system"]  # same names as the hub's "sources" field
MAX_CHUNK_SECONDS = 30.0
STALL_FRAMES = 3  # a source this many frames (90 ms) behind the other is mixed without
MAX_BUFFERED_FRAMES = 7  # about 200 ms: more than that and the oldest frame is dropped, so clocks can't drift apart
MEETINGS_ROOT = PROJECT_ROOT / "data" / "meetings"

_WANTED: dict[str, tuple[Source, ...]] = {"mic": ("mic",), "pc": ("system",), "both": ("mic", "system")}
_NOTICE_KEY: dict[Source, str] = {"mic": "mic", "system": "loopback"}
_END = object()


class CaptureUnavailable(Exception):
    """No source could be opened. The message is a plain reason that ARVEX can say aloud."""


class AudioSource(Protocol):
    def start(self) -> None: ...  # opens the stream
    def stop(self) -> None: ...  # closes it; safe to call twice
    async def read(self) -> np.ndarray: ...  # float32 mono 16 kHz, FRAME_SAMPLES long


def mix_frames(frames: list[np.ndarray]) -> np.ndarray:
    """Sum the frames, halved when there are two so two loud voices don't clip, limited to +-1."""
    length = min(len(f) for f in frames)
    total = np.sum([np.asarray(f, dtype=np.float32)[:length] for f in frames], axis=0)
    if len(frames) > 1:
        total = total * (1.0 / len(frames))
    return np.clip(total, -1.0, 1.0).astype(np.float32)
