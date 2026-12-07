# The voice activity settings and the room's background noise level (the noise floor).
# Part of arvex/audio.py (#1728).

from __future__ import annotations

import collections
import logging
from dataclasses import dataclass

import numpy as np

from .audio_frames import FRAME_SECONDS

log = logging.getLogger("arvex.audio")


@dataclass
class SegmenterConfig:
    threshold: float = 2.5          # speech when RMS > noise floor * threshold
    min_rms: float = 0.006          # ignore anything quieter than this, however quiet the room
    start_frames: int = 3           # consecutive loud frames needed to start (90 ms)
    silence_seconds: float = 0.6    # trailing silence that ends an utterance
    pre_roll_seconds: float = 0.3   # audio kept from before speech started
    min_speech_seconds: float = 0.25
    max_seconds: float = 15.0
    calibration_seconds: float = 1.0  # background heard at startup before speech can start
    noise_window_seconds: float = 3.0  # recent quiet audio the noise floor follows


INITIAL_NOISE_FLOOR = 0.004  # a guess for a quiet room, used until the room has been heard
MIN_MEDIAN_FRAMES = 10  # a median of fewer frames than this means little
SMOOTH_SECONDS = 0.15  # while talking, judge by the average level over this long, so hiss spikes don't count
DEAD_RMS = 0.001  # quieter than any real room: a muted or ducked mic
DEAD_RATIO = 0.25  # ...and this far under the learned floor, so it's a sudden drop, not the room's own level
STEADY_RATIO = 0.5  # quietest tenth of frames at least this share of the median: steady noise, not speech


class NoiseFloor:
    """The room's background level: the median RMS of recent frames heard while nobody was talking.

    A median (not a running average of quiet frames only) means a steady hiss above the starting
    guess still becomes the floor, instead of counting as never-ending speech.
    """

    def __init__(self, config: SegmenterConfig | None = None, initial: float = INITIAL_NOISE_FLOOR) -> None:
        config = config or SegmenterConfig()
        self._history: collections.deque[float] = collections.deque(
            maxlen=max(1, int(config.noise_window_seconds / FRAME_SECONDS)))
        self._needed = min(self._history.maxlen, int(config.calibration_seconds / FRAME_SECONDS))
        self._dropped = 0  # near-silent frames skipped in a row
        self.value = initial
        self._frozen = False  # while ARVEX's own sound plays: it isn't the room's background
        self._learned_while_frozen = False
        self._before_freeze: tuple[list[float], float, int] = ([], initial, 0)

    @property
    def calibrated(self) -> bool:
        return len(self._history) >= self._needed

    def freeze(self) -> None:
        """ARVEX's own sound (the opening music) starts: keep the floor learned so far.

        With too little learned yet (the music at launch), it still learns, so speech over the music
        is heard, and goes back to what it had learned from the real room once the music ends.
        """
        self._frozen = True
        self._learned_while_frozen = not self.calibrated
        self._before_freeze = (list(self._history), self.value, self._dropped)

    def thaw(self) -> None:
        if self._frozen and self._learned_while_frozen:
            history, self.value, self._dropped = self._before_freeze
            self._history.clear()
            self._history.extend(history)  # only the music's frames are dropped
        self._frozen = False

    @property
    def _holding(self) -> bool:
        return self._frozen and not self._learned_while_frozen

    def add(self, rms: float) -> None:
        if self._holding:
            return
        was_calibrated = self.calibrated
        # After ARVEX speaks, Windows echo cancelling can send near-zero frames for a second or two.
        # Counting them would sink the floor and make plain hiss count as speech. A room that really
        # went quiet still gets through once it has stayed that quiet for a whole window.
        dead = was_calibrated and rms < min(DEAD_RMS, DEAD_RATIO * self.value)
        if dead and self._dropped < self._history.maxlen:
            self._dropped += 1
            return
        if not dead:
            self._dropped = 0
        self._history.append(rms)
        self._update()
        if self.calibrated and not was_calibrated:
            log.info("Microphone background level: %.4f (keep quiet for a second after starting)", self.value)

    def forget(self, frames: int) -> None:
        """Drop the last few frames: they started speech, so they aren't background (the median
        shrugs off the quieter ramp-up frames just before them)."""
        if self._holding:  # they were never added
            return
        for _ in range(min(frames, len(self._history))):
            self._history.pop()
        self._update()

    def relearn(self, levels: list[float]) -> None:
        """Start over from these levels: steady "speech" that never paused was really the room getting louder."""
        if self._holding:  # that was ARVEX's own music
            return
        self._history.clear()
        self._history.extend(levels[-self._history.maxlen:])
        self._update()
        log.info("Microphone background level is now %.4f (the room got louder)", self.value)

    def _update(self) -> None:
        if self.calibrated and len(self._history) >= min(MIN_MEDIAN_FRAMES, self._history.maxlen):
            self.value = float(np.median(self._history))
