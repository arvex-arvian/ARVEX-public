"""The echo canceller itself: the NLMS filter and the bulk delay search (#526). Moved out of `echo.py` (#1730)."""

from __future__ import annotations

import collections
import concurrent.futures
import logging
import time

import numpy as np

from .audio import SAMPLE_RATE
from .echo_buffer import (
    DELAY_EDGE_SECONDS,
    DELAY_EVERY_SECONDS,
    DELAY_MARGIN_SECONDS,
    DELAY_MAX_SECONDS,
    DELAY_MIN_CONFIDENCE,
    DELAY_SAME_SECONDS,
    DELAY_SWITCH_CONFIDENCE,
    DELAY_WEAK_REPEATS,
    DOUBLE_TALK_RATIO,
    HISTORY_SECONDS,
    PARTITIONS,
    REFERENCE_SILENCE,
    STEP,
    N,
    ReferenceBuffer,
    SampleClock,
)

log = logging.getLogger("arvex.echo")  # the name its lines had before the split


class EchoCanceller:
    """Subtracts the echo of `reference` from mic frames. `process` takes and returns one 30 ms frame."""

    def __init__(self, reference: ReferenceBuffer, threaded: bool = True) -> None:
        self.reference = reference
        # The delay search takes ~10 ms, too long for the mic loop: it runs on a worker thread.
        self._worker = concurrent.futures.ThreadPoolExecutor(1, "echo-delay") if threaded else None
        self._search: concurrent.futures.Future | None = None
        self._mic_clock = SampleClock()
        self._mic_history: collections.deque[np.ndarray] = collections.deque(maxlen=int(HISTORY_SECONDS / 0.03))
        self._history_end = 0.0
        self.delay = 0.0  # seconds from the PC's sound to the mic, less the margin
        self._next_delay_check = 0.0
        self._found_delay = False
        self.delay_confidence: float | None = None  # how clear the delay in use was when last found (#927)
        self._new_delay: float | None = None  # a different delay found, waiting to be found again
        self._new_count = 0  # how many searches running found it
        self._new_confidence = 0.0  # the weakest of those finds
        self._coupling: collections.deque[float] = collections.deque(maxlen=100)  # mic/reference power, 3 s
        self.reset()

    def reset(self) -> None:
        """Forget what the filter learned (the delay stays)."""
        bins = N + 1
        self._weights = np.zeros((PARTITIONS, bins), dtype=np.complex128)
        self._spectra = np.zeros((PARTITIONS, bins), dtype=np.complex128)
        self._power = np.full(bins, 1e-6)
        self._last_ref = np.zeros(N, dtype=np.float32)

    def process(self, frame: np.ndarray, now: float | None = None) -> np.ndarray:
        mic = np.asarray(frame, dtype=np.float32).reshape(-1)
        if len(mic) != N:
            return mic
        start = self._mic_clock.stamp(N, time.monotonic() if now is None else now)
        if self._mic_clock.jumped:  # the mic was muted for a while: the delay search needs unbroken audio
            self._mic_history.clear()
        self._mic_history.append(mic)
        self._history_end = start + N / SAMPLE_RATE
        if self._search is not None and self._search.done():
            search, self._search = self._search, None
            self._use_delay(search.result())
        if start >= self._next_delay_check and self._search is None:
            self._next_delay_check = start + DELAY_EVERY_SECONDS
            self._start_delay_search()
        ref = self.reference.window(self._history_end - self.delay, N)
        return self._filter(mic, ref)

    def _filter(self, mic: np.ndarray, ref: np.ndarray) -> np.ndarray:
        block = np.concatenate([self._last_ref, ref]).astype(np.float64)
        self._last_ref = ref
        self._spectra = np.roll(self._spectra, 1, axis=0)
        self._spectra[0] = np.fft.rfft(block)
        echo = np.fft.irfft((self._weights * self._spectra).sum(axis=0), 2 * N)[N:]
        error = mic.astype(np.float64) - echo
        ref_power = float(np.mean(ref.astype(np.float64) ** 2))
        if ref_power < REFERENCE_SILENCE:
            return error.astype(np.float32)  # nothing playing: nothing to learn, and nothing to take out
        mic_power = float(np.mean(mic.astype(np.float64) ** 2))
        self._coupling.append(mic_power / ref_power)
        if mic_power > DOUBLE_TALK_RATIO * self._echo_gain() * ref_power:
            return error.astype(np.float32)  # the user is talking: learning now would cancel their voice
        self._power = 0.5 * self._power + 0.5 * np.mean(np.abs(self._spectra) ** 2, axis=0)
        spectrum = np.fft.rfft(np.concatenate([np.zeros(N), error]))
        for p in range(PARTITIONS):
            gradient = np.fft.irfft(STEP * np.conj(self._spectra[p]) * spectrum / (PARTITIONS * self._power + 1e-6))
            gradient[N:] = 0.0  # keep the filter causal and N long per partition
            self._weights[p] += np.fft.rfft(gradient)
        return error.astype(np.float32)

    def _echo_gain(self) -> float:
        """How much of the PC's sound usually reaches the mic: a low percentile, so the user's voice doesn't count."""
        return float(np.percentile(self._coupling, 25)) if len(self._coupling) >= 10 else float("inf")

    def playback_echo(self) -> float | None:
        """Raw echo level expected in the mic now (an upper bound: nothing is assumed cancelled), or None.

        The loudest 30 ms of the reference over the whole delay search range, so it stays safe when the
        delay in use is wrong. None while the echo gain is unknown or nothing plays (#927).
        """
        gain = self._echo_gain()
        if not np.isfinite(gain):
            return None
        ref = self.reference.window(self._history_end, int(DELAY_MAX_SECONDS * SAMPLE_RATE)).astype(np.float64)
        frames = len(ref) // N
        if frames == 0:
            return None
        loudest = float(np.sqrt(np.max(np.mean(ref[:frames * N].reshape(frames, N) ** 2, axis=1))))
        return float(np.sqrt(gain)) * loudest if loudest > 0.0 else None

    def _start_delay_search(self) -> None:
        if len(self._mic_history) < self._mic_history.maxlen // 2:
            return
        mic = np.concatenate(self._mic_history)
        ref = self.reference.window(self._history_end, len(mic) + int(DELAY_MAX_SECONDS * SAMPLE_RATE))
        if self._worker is None:
            self._use_delay(find_delay(mic, ref))
        else:
            self._search = self._worker.submit(find_delay, mic, ref)

    def _use_delay(self, found: tuple[float, float] | None) -> None:
        if found is None:
            self._new_delay = None  # "running" means searches in a row
            recent = self.reference.window(self._history_end, int(DELAY_MAX_SECONDS * SAMPLE_RATE)).astype(np.float64)
            if len(recent) and np.mean(recent ** 2) >= REFERENCE_SILENCE:
                self.delay_confidence = None  # sound played but no clear peak: the delay in use is not sure now (#927)
            return
        delay, confidence = found
        if self._found_delay and abs(delay - self.delay) <= DELAY_SAME_SECONDS:
            self._new_delay = None
            self.delay_confidence = confidence
            return
        # A new delay must be found twice running with a clear peak, or many times running with weak ones,
        # before the filter moves to it: on Dilshan's PC false matches (~330-500 ms, confidence 5-8, never
        # the same twice for long) kept flipping it away from the real ~90 ms (usually 10-48), resetting it
        # each time. Weak but steady still wins in the end, e.g. after a switch to slower speakers.
        if self._new_delay is None or abs(delay - self._new_delay) > DELAY_SAME_SECONDS:
            self._new_delay, self._new_count, self._new_confidence = delay, 0, confidence
        self._new_count += 1
        self._new_confidence = min(self._new_confidence, confidence)
        clear = self._new_count >= 2 and self._new_confidence >= DELAY_SWITCH_CONFIDENCE
        if self._found_delay and not clear and self._new_count < DELAY_WEAK_REPEATS:
            return
        self._new_delay = None
        log.info("Echo delay %.0f ms (confidence %.1f)", (delay + DELAY_MARGIN_SECONDS) * 1000, confidence)
        self.delay, self._found_delay = delay, True
        self.delay_confidence = confidence
        self.reset()


def find_delay(mic: np.ndarray, ref: np.ndarray) -> tuple[float, float] | None:
    """How long the PC's sound takes to reach the mic (less the margin), by cross-correlation, and how sure.

    `ref` ends where `mic` ends and starts DELAY_MAX_SECONDS earlier. None if nothing clear was found.
    """
    mic = mic.astype(np.float64)
    ref = ref.astype(np.float64)
    span = len(ref) - len(mic)
    if np.mean(ref ** 2) < REFERENCE_SILENCE or np.mean(mic ** 2) < REFERENCE_SILENCE:
        return None
    size = 1 << (len(ref) + len(mic)).bit_length()
    # GCC-PHAT: whitened, so the peak is sharp whatever the voice's spectrum.
    cross = np.fft.rfft(mic, size) * np.conj(np.fft.rfft(ref, size))
    corr = np.fft.irfft(cross / (np.abs(cross) + 1e-9), size)
    # mic[i] matches ref[i + span - lag]; lags 0..span live at the end of the circular result.
    lags = np.concatenate([corr[-span:], corr[:1]])  # index = lag in samples
    lag = int(np.argmax(np.abs(lags)))
    confidence = float(np.abs(lags[lag]) / (np.mean(np.abs(lags)) + 1e-12))
    if confidence < DELAY_MIN_CONFIDENCE:
        return None
    if lag > span - DELAY_EDGE_SECONDS * SAMPLE_RATE:  # at the end of the search: on Dilshan's PC always false
        return None
    return max(0.0, lag / SAMPLE_RATE - DELAY_MARGIN_SECONDS), confidence
