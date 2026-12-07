"""Fakes for the quick listening tests (#1980): synthetic frames and a transcriber whose partials follow a script."""

from __future__ import annotations

import asyncio

import numpy as np

from arvex.assistant import Assistant
from arvex.audio import SegmenterConfig
from arvex.audio_frames import FRAME_SAMPLES, FRAME_SECONDS
from arvex.stt import Transcript

from .fakes import FakeBrain, FakeMic, FakeSynth, FakeTranscriber, RecordingHub

NO_CALIBRATION = SegmenterConfig(calibration_seconds=0.0)  # the default pause rule (0.6 s) and cap (15 s)
_rng = np.random.default_rng(1980)


def speech_frame(k: int) -> np.ndarray:
    t = np.arange(FRAME_SAMPLES) / 16000 + k * FRAME_SECONDS
    return (0.2 * np.sin(2 * np.pi * 220 * t)).astype(np.float32)


def noise_frame(rms: float = 0.05) -> np.ndarray:
    """A fan or game noise: well above the speech threshold, so the pause rule never ends the turn."""
    return (rms * _rng.standard_normal(FRAME_SAMPLES)).astype(np.float32)


def quiet_frame() -> np.ndarray:
    return np.zeros(FRAME_SAMPLES, dtype=np.float32)


class ScriptedPartials(FakeTranscriber):
    """Partials hear the scripted words up to the segmenter's audio clock. A word still being spoken shows as its
    first half, as Whisper shows a cut-off word, so the words only settle once it is finished."""

    def __init__(self, final=("Open my mail.",), confidence=0.9):
        super().__init__(list(final))
        self.words: list[tuple[str, float, float]] = []  # (word, start, end), audio clock
        self.clock = lambda: 0.0
        self.confidence = confidence
        self.partial_calls = 0
        self.texts: list[str] = []
        self.times: list[float] = []  # audio clock at each partial

    def heard(self, now: float) -> str:
        said = [w for w, start, end in self.words if end <= now]
        said += [w[: len(w) // 2] for w, start, end in self.words if start <= now < end and len(w) // 2]
        return " ".join(said)

    async def transcribe_partial(self, audio):
        self.partial_calls += 1
        text = self.heard(self.clock())
        self.texts.append(text)
        self.times.append(self.clock())
        return Transcript(text, self.confidence)


def make_assistant(transcriber, **kwargs) -> Assistant:
    assistant = Assistant(RecordingHub(), FakeBrain(), FakeSynth(), transcriber, kwargs.pop("mic", None) or FakeMic(),
                          segmenter_config=kwargs.pop("segmenter_config", NO_CALIBRATION), **kwargs)
    if isinstance(transcriber, ScriptedPartials):
        transcriber.clock = lambda: assistant._listen_segmenter.audio_seconds
    return assistant


class Turn:
    """Feeds frames to a not-running assistant's listen feed, one at a time, letting each partial finish."""

    def __init__(self, assistant: Assistant, quick: bool = True) -> None:
        self.a = assistant
        self.future = asyncio.get_running_loop().create_future()
        assistant._listen_future = self.future
        assistant._listen_deadline = float("inf")
        assistant._listen_segmenter.reset()
        if quick:
            assistant._begin_quick_turn()
        self.ended_at: float | None = None  # audio clock when the future got its segment

    @property
    def now(self) -> float:
        return self.a._listen_segmenter.audio_seconds

    async def feed(self, frame: np.ndarray) -> None:
        await self.a._feed_listen(frame)
        task = self.a._partial_task
        if task is not None and not task.done():
            await asyncio.wait({task}, timeout=2.0)
        if self.future.done() and self.ended_at is None:
            self.ended_at = self.now

    async def frames(self, make, seconds: float) -> None:
        for k in range(round(seconds / FRAME_SECONDS)):
            if self.future.done():
                return
            await self.feed(make(k))

    async def say(self, transcriber: ScriptedPartials, words: list[str], word_seconds=0.3, pause_after=None,
                  pause_seconds=0.0, pause_frame=noise_frame) -> float:
        """Speak the words (a pause after word number `pause_after`); returns the audio time the last one ended."""
        for i, word in enumerate(words):
            transcriber.words.append((word, self.now, float("inf")))
            await self.frames(speech_frame, word_seconds)
            transcriber.words[-1] = (word, transcriber.words[-1][1], self.now)
            if pause_after is not None and i == pause_after:
                await self.frames(lambda k: pause_frame(), pause_seconds)
        return self.now
