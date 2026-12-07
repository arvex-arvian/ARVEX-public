"""Meeting notes: chunks of mixed audio and the transcript lines they become, moved out of `transcribe.py` (#1740).

Audio only ever exists as in-memory chunks that are dropped after they are decoded. Timestamps come
from the number of audio frames seen, not the clock, so they are exact in tests and only approximate
in real life (a source that drifts has frames dropped by the capture). Nothing here logs speech, and
nothing here touches the network or the disk.
"""

from __future__ import annotations

from collections.abc import AsyncIterator, Callable
from dataclasses import dataclass

import numpy as np

from ..audio import FRAME_SAMPLES, FRAME_SECONDS, SegmenterConfig, SpeechSegmenter
from .capture_base import MAX_CHUNK_SECONDS
from .capture_dual import DualCapture
from .capture_keep import AudioKeeper

SAMPLE_RATE = 16_000


@dataclass(frozen=True)
class Chunk:
    start_s: float  # seconds since the session started, counted in audio frames
    audio: np.ndarray  # float32 mono 16 kHz, 30 s at most

    @property
    def seconds(self) -> float:
        return len(self.audio) / SAMPLE_RATE


@dataclass(frozen=True)
class TranscriptLine:
    start_s: float
    end_s: float
    text: str  # never empty, and never logged
    gap: bool = False  # True: this stretch of audio was not transcribed, and `text` says so

    def render(self) -> str:
        if self.gap:
            return f"[gap {clock_text(self.start_s)}–{clock_text(self.end_s)}, not transcribed]"
        return f"[{clock_text(self.start_s)}] {self.text}"


def clock_text(seconds: float) -> str:
    whole = max(0, int(seconds))
    return f"{whole // 3600:02d}:{whole % 3600 // 60:02d}:{whole % 60:02d}"


def _gap(start_s: float, end_s: float) -> TranscriptLine:
    return TranscriptLine(start_s, end_s, "not transcribed", gap=True)


async def timed_chunks(
    capture: DualCapture, paused: Callable[[], bool], keeper: AudioKeeper | None = None,
    config: SegmenterConfig | None = None,
) -> AsyncIterator[Chunk]:
    """Mixed audio split at pauses into chunks of at most 30 s, until the capture ends.

    While `paused()` is true every frame is thrown away (never queued) but still counted, so later
    timestamps stay right. When the capture ends, the speech still being collected is flushed.
    """
    segmenter = SpeechSegmenter(config or SegmenterConfig(max_seconds=MAX_CHUNK_SECONDS))
    frames = 0
    was_paused = False

    def make(audio: np.ndarray) -> Chunk:
        if keeper is not None:
            keeper.save(audio)
        return Chunk(max(0.0, (frames - len(audio) / FRAME_SAMPLES) * FRAME_SECONDS), audio)

    async for frame in capture.mixed():
        frames += 1
        if paused():
            if not was_paused:
                segmenter.reset()  # half a sentence from before the pause is not kept
            was_paused = True
            continue
        was_paused = False
        audio = segmenter.process(frame)
        if audio is not None:
            yield make(audio)
    tail = segmenter.flush()
    if tail is not None:
        yield make(tail)
