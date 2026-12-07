# The energy-based voice activity segmenter: 30 ms frames in, whole utterances out.
# Part of arvex/audio.py (#1728).

from __future__ import annotations

import collections
import logging
import math
from typing import Literal

import numpy as np

from .audio_frames import FRAME_SAMPLES, FRAME_SECONDS
from .audio_noise import SMOOTH_SECONDS, STEADY_RATIO, NoiseFloor, SegmenterConfig

log = logging.getLogger("arvex.audio")


class SpeechSegmenter:
    """Turns a stream of 30 ms frames into complete utterances.

    Feed frames with `process()`; it returns a float32 array when an utterance
    ends and None otherwise. `level` (0..1) is suitable for driving the UI.
    """

    def __init__(self, config: SegmenterConfig | None = None, noise: NoiseFloor | None = None) -> None:
        self.config = config or SegmenterConfig()
        self.noise = noise or NoiseFloor(self.config)  # segmenters on the same mic can share one
        self.level = 0.0
        # How the last utterance ended (#1980): set when one is handed over, cleared when the next speech starts.
        self.last_end: Literal["pause", "cap", "stable"] | None = None
        self.utterance = 0  # +1 at each speech start, so a late partial can tell its utterance is over
        self._clock_frames = 0  # every frame ever processed: the audio clock quick listening times by
        self.reset()

    @property
    def noise_floor(self) -> float:
        return self.noise.value

    def reset(self) -> None:
        pre_roll = max(1, int(self.config.pre_roll_seconds / FRAME_SECONDS))
        self._pre_roll: collections.deque[np.ndarray] = collections.deque(maxlen=pre_roll)
        self._frames: list[np.ndarray] = []
        self._recent: collections.deque[float] = collections.deque(maxlen=max(1, round(SMOOTH_SECONDS / FRAME_SECONDS)))
        self._loud_run = 0
        self._silent_run = 0
        self._speech_frames = 0
        self.in_speech = False

    @property
    def audio_seconds(self) -> float:
        """Audio time: every frame this segmenter has processed, at 30 ms each. Never goes back."""
        return self._clock_frames * FRAME_SECONDS

    @property
    def speech_seconds(self) -> float:
        return self._speech_frames * FRAME_SECONDS if self.in_speech else 0.0

    @property
    def silent_seconds(self) -> float:
        """The trailing quiet run of the utterance being collected."""
        return self._silent_run * FRAME_SECONDS if self.in_speech else 0.0

    def tail(self, seconds: float) -> np.ndarray | None:
        """The last `seconds` of the utterance being collected (a copy), or None when nobody is talking."""
        if not self.in_speech or not self._frames:
            return None
        return np.concatenate(self._frames[-max(1, math.ceil(seconds / FRAME_SECONDS - 1e-9)):])

    def end_now(self) -> np.ndarray | None:
        """Like flush(), for a turn whose words stopped changing: last_end is "stable" when it returns audio."""
        audio = self.flush()
        if audio is not None:
            self.last_end = "stable"
        return audio

    def flush(self) -> np.ndarray | None:
        """The utterance still being collected (if it has enough speech in it), then start over."""
        audio = None
        if self.in_speech and self._speech_frames * FRAME_SECONDS >= self.config.min_speech_seconds:
            audio = np.concatenate(self._frames)
        self.reset()
        return audio

    def _threshold(self) -> float:
        return max(self.config.min_rms, self.noise_floor * self.config.threshold)

    def threshold(self) -> float:
        """The RMS a frame must pass to count as speech (HQ's live levels chart, #923)."""
        return self._threshold()

    def _is_loud(self, rms: float) -> bool:
        return rms > self._threshold()

    def process(self, frame: np.ndarray) -> np.ndarray | None:
        frame = np.asarray(frame, dtype=np.float32).reshape(-1)
        rms = float(np.sqrt(np.mean(frame * frame))) if frame.size else 0.0
        self._clock_frames += 1
        self.level = float(min(1.0, rms * 12.0))
        loud = self._is_loud(rms)

        if not self.in_speech:
            # Track the room's background noise only while nobody is talking.
            self.noise.add(rms)
            self._pre_roll.append(frame)
            self._recent.append(rms)
            if not self.noise.calibrated:
                return None  # still learning how loud the room is
            self._loud_run = self._loud_run + 1 if loud else 0
            if self._loud_run >= self.config.start_frames:
                self.noise.forget(self._loud_run)
                loud = list(self._recent)[-self._loud_run:]  # judge the start of speech by speech alone
                self._recent.clear()
                self._recent.extend(loud)
                log.debug("Speech started (floor %.4f, threshold %.4f)", self.noise_floor, self._threshold())
                self.in_speech = True
                self.utterance += 1
                self.last_end = None
                self._frames = list(self._pre_roll)
                self._speech_frames = self._loud_run
                self._silent_run = 0
            return None

        self._frames.append(frame)
        self._recent.append(rms)
        # One loud frame in a hiss is a spike; real speech keeps the short average up.
        if self._is_loud(float(np.mean(self._recent))):
            self._speech_frames += 1
            self._silent_run = 0
        else:
            self._silent_run += 1

        duration = len(self._frames) * FRAME_SECONDS
        ended = self._silent_run * FRAME_SECONDS >= self.config.silence_seconds
        if ended or duration >= self.config.max_seconds:
            speech_seconds = self._speech_frames * FRAME_SECONDS
            log.debug("Speech ended after %.1f s (%s; floor %.4f, threshold %.4f)", duration,
                      "pause" if ended else "time limit", self.noise_floor, self._threshold())
            audio = np.concatenate(self._frames)
            if not ended:
                levels = [float(np.sqrt(np.mean(f * f))) for f in self._frames]
                # Speech dips between syllables; a level this steady for max_seconds is a fan or hiss.
                if np.percentile(levels, 10) >= STEADY_RATIO * np.median(levels):
                    self.noise.relearn(levels)
            self.reset()
            if speech_seconds < self.config.min_speech_seconds:
                return None
            self.last_end = "pause" if ended else "cap"
            return audio
        return None


def segment_levels(audio: np.ndarray) -> tuple[float, float]:
    """A segment's loudest 30 ms frame and its whole-clip level, both RMS like the room's background level."""
    if not audio.size:
        return 0.0, 0.0
    samples = audio.astype(np.float32, copy=False).reshape(-1)
    frames = samples[: samples.size // FRAME_SAMPLES * FRAME_SAMPLES].reshape(-1, FRAME_SAMPLES)
    peak = float(np.sqrt(np.mean(frames * frames, axis=1)).max()) if len(frames) else 0.0
    average = float(np.sqrt(np.mean(samples * samples)))
    return max(peak, average), average  # a clip shorter than a frame: its one level is its peak too
