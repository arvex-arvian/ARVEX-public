"""Microphone capture and a simple energy-based voice activity segmenter."""

from __future__ import annotations

import collections
import logging
from dataclasses import dataclass

import numpy as np

# The audio code moved to audio_<part>.py in #1728; every name other code imports is re-exported here.
# The barge-in detector stays here: tests/test_glitches.py reads its log line from this file.
# Code that opens the mic looks Microphone up here, so a test that patches arvex.audio.Microphone reaches it.
from .audio_devices import (  # noqa: F401
    SILENT_RMS,
    MicCheck,
    _parse_device,
    check_mic,
    list_input_devices,
    measure_level,
    mics_that_hear,
    silent_mic_advice,
)
from .audio_frames import DECODE_TIMEOUT, FRAME_SAMPLES, FRAME_SECONDS, SAMPLE_RATE  # noqa: F401
from .audio_mic import Microphone, decode_audio  # noqa: F401
from .audio_noise import (  # noqa: F401
    DEAD_RATIO,
    DEAD_RMS,
    INITIAL_NOISE_FLOOR,
    MIN_MEDIAN_FRAMES,
    SMOOTH_SECONDS,
    STEADY_RATIO,
    NoiseFloor,
    SegmenterConfig,
)
from .audio_segment import SpeechSegmenter, segment_levels  # noqa: F401

log = logging.getLogger(__name__)


@dataclass
class BargeInConfig:
    ignore_seconds: float = 0.6     # the start of every clip: playback starts late and ARVEX's voice ramps up
    sustain_seconds: float = 0.15   # talking this long over ARVEX cuts it off; a click doesn't
    noise_ratio: float = 4.0        # speech must beat the room's background by this much...
    echo_ratio: float = 2.0         # ...and the loud parts of ARVEX's own voice in the mic by this much
    echo_percentile: float = 90.0   # the "loud parts": a median let ARVEX's louder words cut itself off
    min_rms: float = 0.02           # never quieter than this
    echo_window_seconds: float = 10.0  # recent playback audio the echo level follows, kept across replies
    pre_roll_seconds: float = 0.3   # the talking that triggered plus 150 ms, so those words are transcribed
                                    # too, without much of ARVEX's own voice before them
    early_seconds: float = 0.0      # the start of a clip, when the learned echo is least reliable (#927); 0 = off
    early_echo_ratio: float = 8.0   # ...only a mic this far over the echo (learned or playback, the larger) cuts in
    unsure_below: float = 0.0       # an echo delay less clear than this raises the echo ratio; 0 = never
    unsure_echo_factor: float = 1.5


def _fmt(value: float | None, spec: str) -> str:
    return "none" if value is None else spec % value


POSSIBLE_ECHO_RATIO = 3.0  # a cut-in under this many times ARVEX's echo is tagged "possible echo" in the log


class BargeInDetector:
    """Notices the user starting to talk while ARVEX's voice plays from the speakers.

    A simple guard, without voice ID: the echo level is how loud ARVEX's own voice gets in the
    mic (a high percentile of the mic level while it talks, learned over recent replies), and
    speech must stay well above it for `sustain_seconds`. `voice_check` is the
    hook for voice ID (#252): given the audio that triggered, it returns False to ignore it.
    """

    def __init__(self, noise: NoiseFloor, config: BargeInConfig | None = None, voice_check=None) -> None:
        self.config = config or BargeInConfig()
        self.noise = noise  # read only: echo must never raise the room's floor
        self.voice_check = voice_check
        self._echo: collections.deque[float] = collections.deque(
            maxlen=max(1, int(self.config.echo_window_seconds / FRAME_SECONDS)))
        # This clip's own echo: in the long window a clip's loud start is too few frames to move the percentile,
        # so a well-cancelled last reply left the level at the room's and ARVEX's first words cut it off (#823).
        self._clip_echo: list[float] = []
        self._pre_roll: collections.deque[np.ndarray] = collections.deque(
            maxlen=max(1, int(self.config.pre_roll_seconds / FRAME_SECONDS)))
        self._recent: collections.deque[float] = collections.deque(maxlen=max(1, round(SMOOTH_SECONDS / FRAME_SECONDS)))
        self._ignore = int(self.config.ignore_seconds / FRAME_SECONDS)
        self._sustain = max(1, int(self.config.sustain_seconds / FRAME_SECONDS))
        self._clip_frames = 0
        self._loud_run = 0
        self._raw_loud: collections.deque[bool] = collections.deque(maxlen=self._sustain)
        self._playback_echo: float | None = None
        self._delay_confidence: float | None = None
        self._unsure = False

    def reset(self) -> None:
        """Start a new reply: forget the audio of the last one, but keep the echo level it learned.

        Speakers and room don't change between replies, and a reply's first words would otherwise
        be judged against an echo level learned only from its quiet start.
        """
        self._pre_roll.clear()
        self.start_clip()

    def start_clip(self) -> None:
        self._clip_frames = 0
        self._clip_echo = []
        self._loud_run = 0
        self._recent.clear()
        self._raw_loud.clear()

    def seconds_into_clip(self) -> float:
        return self._clip_frames * FRAME_SECONDS

    def _is_unsure(self) -> bool:
        below = self.config.unsure_below
        return below > 0 and (self._delay_confidence is None or self._delay_confidence < below)

    def _echo_ratio(self) -> float:
        return self.config.echo_ratio * (self.config.unsure_echo_factor if self._is_unsure() else 1.0)

    def threshold(self) -> float:
        base = max(self.config.min_rms, self.noise.value * self.config.noise_ratio,
                   self.echo_level() * self._echo_ratio())
        if self.seconds_into_clip() < self.config.early_seconds:
            # the learned echo may be too low early in a clip: never trust it alone (#927)
            echo = max(self.echo_level(), self._playback_echo or 0.0)
            return max(base, echo * self.config.early_echo_ratio)
        return base

    def echo_level(self) -> float:
        levels = [float(np.percentile(echo, self.config.echo_percentile)) for echo in (self._echo, self._clip_echo)
                  if echo]
        return max(levels, default=0.0)

    def _learn_echo(self, rms: float) -> None:
        self._echo.append(rms)
        self._clip_echo.append(rms)

    def pre_roll(self) -> list[np.ndarray]:
        return list(self._pre_roll)

    def process(self, frame: np.ndarray, playback_echo: float | None = None,
                delay_confidence: float | None = None) -> bool:
        """True once the user has talked over ARVEX for long enough.

        `playback_echo` (the echo level expected from what plays now) and `delay_confidence` (of the echo
        delay) come from the echo canceller (#927). They are only read, never learned from.
        """
        self._playback_echo, self._delay_confidence = playback_echo, delay_confidence
        unsure = self._is_unsure()
        if unsure != self._unsure:
            self._unsure = unsure
            if unsure:
                log.info("Barge-in: echo delay unsure (confidence %s < %.0f), echo ratio %.1f -> %.1f",
                         _fmt(delay_confidence, "%.1f"), self.config.unsure_below,
                         self.config.echo_ratio, self._echo_ratio())
            else:
                log.info("Barge-in: echo delay sure again (confidence %.1f)", delay_confidence)
        frame = np.asarray(frame, dtype=np.float32).reshape(-1)
        rms = float(np.sqrt(np.mean(frame * frame))) if frame.size else 0.0
        self._pre_roll.append(frame)
        self._clip_frames += 1
        if self._clip_frames <= self._ignore:
            self._learn_echo(rms)
            return False
        self._recent.append(rms)
        threshold = self.threshold()
        loud = float(np.mean(self._recent)) > threshold
        self._raw_loud.append(rms > threshold)
        if not loud:  # the user's own words must not raise the echo level they are judged against
            self._learn_echo(rms)
        self._loud_run = self._loud_run + 1 if loud else 0
        # Speech dips for a frame between syllables, so one quiet frame is fine; a click's smoothed tail
        # (loud on average, but quiet frames) isn't.
        if self._loud_run < self._sustain or sum(self._raw_loud) < self._sustain - 1:
            return False
        self._loud_run = 0
        self._raw_loud.clear()
        if self.voice_check is not None and not self.voice_check(np.concatenate(self.pre_roll())):
            return False
        level, echo = float(np.mean(self._recent)), self.echo_level()
        # Only a log tag, to collect data on cut-ins that may be ARVEX hearing itself (#920): the rule is unchanged.
        log.info("Barge-in: mic level %.4f over threshold %.4f (ARVEX's echo %.4f, room %.4f) "
                 "at %.2f s into the clip, delay confidence %s, playback echo %s%s",
                 level, self.threshold(), echo, self.noise.value,
                 self.seconds_into_clip(), _fmt(delay_confidence, "%.1f"), _fmt(playback_echo, "%.4f"),
                 ", possible echo" if echo > 0 and level < POSSIBLE_ECHO_RATIO * echo else "")
        return True
