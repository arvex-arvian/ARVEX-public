"""A scripted `Bridge` for tests (#1364): no mic, speaker, phone or network.

The other side is a list of 30 ms frames built with `room()` (quiet room noise) and `tone()` (a steady tone
standing in for a spoken line). The fake transcriber names every scripted tone it finds in a turn, so a turn
that swallowed ARVEX's own echo comes back with the echo's words in it. `speak()` records the line and plays
`echo` frames through the guard, as the phone would play ARVEX's voice back into the mic.
The call loop's tests (#2074) use it too.
"""

from __future__ import annotations

import threading
from collections.abc import Iterable, Mapping, Sequence

import numpy as np

from ..audio_frames import FRAME_SAMPLES, SAMPLE_RATE
from .bridge import Turn, TurnTaker

ROOM_RMS = 0.002  # a quiet room, well under the segmenter's 0.006 floor
SPEECH_LEVEL = 0.1  # a tone's peak, about a voice through a phone speaker
_SEEN = 0.25  # a tone counts as heard at this share of the loudest one in the turn


def _split(signal: np.ndarray) -> list[np.ndarray]:
    signal = signal.astype(np.float32)
    return [signal[i:i + FRAME_SAMPLES] for i in range(0, signal.size - FRAME_SAMPLES + 1, FRAME_SAMPLES)]


def room(seconds: float, seed: int = 0) -> list[np.ndarray]:
    """`seconds` of quiet room noise as frames."""
    n = round(seconds * SAMPLE_RATE / FRAME_SAMPLES) * FRAME_SAMPLES
    return _split(np.random.default_rng(seed).normal(0.0, ROOM_RMS, n))


def tone(hz: float, seconds: float, level: float = SPEECH_LEVEL) -> list[np.ndarray]:
    """`seconds` of a steady tone over room noise: one scripted spoken line."""
    n = round(seconds * SAMPLE_RATE / FRAME_SAMPLES) * FRAME_SAMPLES
    t = np.arange(n) / SAMPLE_RATE
    noise = np.random.default_rng(int(hz)).normal(0.0, ROOM_RMS, n)
    return _split(level * np.sin(2 * np.pi * hz * t) + noise)


class FakeBridge:
    """Plays `frames` through a `TurnTaker`; `transcripts` maps each tone's pitch (Hz) to its words."""

    def __init__(self, frames: Iterable[np.ndarray], transcripts: Mapping[float, str],
                 echo: Sequence[np.ndarray] = ()) -> None:
        self.transcripts = dict(transcripts)
        self.echo = list(echo)
        self.taker = TurnTaker(self._transcribe)
        self.spoken: list[str] = []
        self.fed = 0  # frames the other side's script has played so far
        self._frames = iter(frames)
        self._closed = threading.Event()

    def _transcribe(self, audio: np.ndarray) -> str:
        spectrum = np.abs(np.fft.rfft(audio))
        freqs = np.fft.rfftfreq(audio.size, 1 / SAMPLE_RATE)
        heard = {hz: float(spectrum[np.abs(freqs - hz).argmin()]) for hz in self.transcripts}
        loudest = max(heard.values(), default=0.0)
        return " ".join(self.transcripts[hz] for hz in sorted(heard)
                        if loudest and heard[hz] >= _SEEN * loudest and heard[hz] > 10 * ROOM_RMS * audio.size ** 0.5)

    def next_turn(self) -> Turn:
        while not self._closed.is_set():
            frame = next(self._frames, None)
            if frame is None:  # the script is over: the room stays quiet
                frame = room(FRAME_SAMPLES / SAMPLE_RATE, seed=self.fed)[0]
            self.fed += 1
            turn = self.taker.feed(frame)
            if turn is not None:
                if turn.kind == "hang_up":
                    self.close()
                return turn
        return Turn("closed")

    def speak(self, text: str) -> None:
        if self._closed.is_set():
            return
        self.spoken.append(text)
        self.taker.speaking()
        for frame in self.echo:
            self.taker.feed(frame)
        self.taker.spoke()

    def close(self) -> None:
        self._closed.set()
