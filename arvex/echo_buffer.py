"""Echo cancelling's tuning and its timed buffer of what the PC played (#526). Moved out of `echo.py` (#1730)."""

from __future__ import annotations

import threading
import time

import numpy as np

from .audio import FRAME_SAMPLES, SAMPLE_RATE

N = FRAME_SAMPLES  # one 30 ms block
PARTITIONS = 8  # filter tail: 8 x 30 ms = 240 ms of room echo after the bulk delay
STEP = 0.7  # NLMS step size
DELAY_MAX_SECONDS = 0.5  # the longest speaker + driver latency searched for
DELAY_EDGE_SECONDS = 0.03  # a peak this close to DELAY_MAX_SECONDS is ignored
DELAY_MARGIN_SECONDS = 0.03  # start the filter a little early, so the direct path is never cut off
DELAY_EVERY_SECONDS = 1.0  # how often the bulk delay is checked while something plays
DELAY_SWITCH_CONFIDENCE = 10.0  # a delay must be this clear to replace the one in use
DELAY_WEAK_REPEATS = 5  # ...or found this many searches running, however weakly
DELAY_SAME_SECONDS = 0.02  # delays this close count as the same (the filter's margin covers the difference)
DELAY_MIN_CONFIDENCE = 4.0  # the correlation peak must stand this far above its average
HISTORY_SECONDS = 2.0  # mic and reference kept for the delay search
DOUBLE_TALK_RATIO = 4.0  # mic this much louder than the echo the room gives: the user is talking, don't adapt
REFERENCE_SILENCE = 1e-6  # reference power below this: nothing is playing
ANCHOR_SLIP_SECONDS = 0.1  # a block this far off its counted time means the stream stopped and restarted


class SampleClock:
    """Times a stream by counting samples, re-anchoring only when the stream clearly paused."""

    def __init__(self) -> None:
        self._anchor: float | None = None
        self._count = 0
        self.jumped = False  # the last block started a new run (the stream paused before it)

    def stamp(self, samples: int, now: float) -> float:
        """The time of the first sample of a block of `samples` that finished arriving at `now`."""
        start = now - samples / SAMPLE_RATE
        counted = None if self._anchor is None else self._anchor + self._count / SAMPLE_RATE
        self.jumped = counted is None or abs(start - counted) > ANCHOR_SLIP_SECONDS
        if self.jumped:
            self._anchor, self._count = start, 0  # first block, or the stream paused
            counted = start
        self._count += samples
        return counted


class ReferenceBuffer:
    """What the speakers played, by time. Filled from an audio thread, read by the canceller."""

    def __init__(self, seconds: float = HISTORY_SECONDS + DELAY_MAX_SECONDS + 1.0) -> None:
        self._size = int(seconds * SAMPLE_RATE)
        self._data = np.zeros(self._size, dtype=np.float32)
        self._end_time: float | None = None  # time just after the newest sample
        self._clock = SampleClock()
        self._lock = threading.Lock()

    def add(self, samples: np.ndarray, now: float | None = None) -> None:
        samples = np.asarray(samples, dtype=np.float32).reshape(-1)[-self._size:]
        start = self._clock.stamp(len(samples), time.monotonic() if now is None else now)
        with self._lock:
            if self._end_time is not None:
                gap = int(round((start - self._end_time) * SAMPLE_RATE))
                if gap > 0:  # silence Windows didn't deliver
                    self._push(np.zeros(min(gap, self._size), dtype=np.float32))
                elif gap < 0:  # re-anchored a little early: overwrite the overlap
                    self._data = np.roll(self._data, -gap)
                    self._data[:-gap] = 0.0
            self._push(samples)
            self._end_time = start + len(samples) / SAMPLE_RATE

    def _push(self, samples: np.ndarray) -> None:
        n = len(samples)
        self._data = np.roll(self._data, -n)
        self._data[-n:] = samples

    def window(self, end: float, samples: int) -> np.ndarray:
        """`samples` of playback ending at time `end`; silence for anything not recorded."""
        out = np.zeros(samples, dtype=np.float32)
        with self._lock:
            if self._end_time is None:
                return out
            stop = self._size - int(round((self._end_time - end) * SAMPLE_RATE))
            start = stop - samples
            lo, hi = max(start, 0), min(stop, self._size)
            if hi > lo:
                out[lo - start:hi - start] = self._data[lo:hi]
        return out
