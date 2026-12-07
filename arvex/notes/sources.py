"""PC sound ("loopback") as an audio source: what the default output device is playing, as 16 kHz mono.

The `soundcard` package does the WASAPI loopback on Windows. It is imported only inside `start()`, so
tests and other systems never need it. The conversion helpers here are plain numpy.
"""

from __future__ import annotations

import asyncio
import logging
import threading

import numpy as np

from ..audio import FRAME_SAMPLES, SAMPLE_RATE

log = logging.getLogger(__name__)

BLOCK_SECONDS = 0.03  # how much PC sound is read from the driver at a time


def to_mono_16k(block: np.ndarray, rate: int) -> np.ndarray:
    """Float samples (frames, channels) or (frames,) at `rate` Hz as mono float32 at 16 kHz."""
    data = np.asarray(block, dtype=np.float32)
    if data.ndim == 2:
        data = data.mean(axis=1)
    if rate == SAMPLE_RATE or data.size == 0:
        return data.astype(np.float32, copy=False)
    ratio = rate / SAMPLE_RATE
    width = max(1, round(ratio))
    if width > 1:  # a moving average as a cheap low-pass, so high sounds don't fold back into speech
        data = np.convolve(data, np.full(width, 1.0 / width, dtype=np.float32), mode="same")
    out_len = int(len(data) / ratio)
    return np.interp(np.arange(out_len) * ratio, np.arange(len(data)), data).astype(np.float32)


class Reblocker:
    """Collects samples of any block size and hands back exact `FRAME_SAMPLES` frames."""

    def __init__(self) -> None:
        self._pending = np.zeros(0, dtype=np.float32)

    def add(self, samples: np.ndarray) -> list[np.ndarray]:
        self._pending = np.concatenate([self._pending, samples])
        frames = []
        while len(self._pending) >= FRAME_SAMPLES:
            frames.append(self._pending[:FRAME_SAMPLES].copy())
            self._pending = self._pending[FRAME_SAMPLES:]
        return frames


def _speakers(sc) -> list:
    return list(sc.all_speakers())


def list_output_devices() -> list[str]:
    """Output devices whose sound can be captured, as "number: name" lines."""
    import soundcard as sc

    return [f"{index}: {speaker.name}" for index, speaker in enumerate(_speakers(sc))]


def _pick_speaker(sc, device: str | None):
    """The default output, or the one named by number or (part of) its name, like ARVEX_MIC_DEVICE."""
    if not device:
        return sc.default_speaker()
    speakers = _speakers(sc)
    wanted = device.strip()
    if wanted.isdigit() and int(wanted) < len(speakers):
        return speakers[int(wanted)]
    for speaker in speakers:
        if wanted.lower() in speaker.name.lower():
            return speaker
    raise RuntimeError(f"no output device matches {device!r}")


class LoopbackSource:
    """Records what the PC is playing. A reader thread feeds `read()`; an error ends `read()` with it raised.

    While nothing plays, Windows delivers no sound and `read()` simply waits: quiet is not a failure.
    """

    def __init__(self, device: str | None = None) -> None:
        self.device = device
        self.queue: asyncio.Queue = asyncio.Queue(maxsize=400)
        self._recorder = None
        self._thread: threading.Thread | None = None
        self._stop = threading.Event()
        self._loop: asyncio.AbstractEventLoop | None = None

    def start(self) -> None:
        import soundcard as sc

        self._loop = asyncio.get_running_loop()
        while not self.queue.empty():  # a reopen must not replay the old error
            self.queue.get_nowait()
        speaker = _pick_speaker(sc, self.device)
        loopback = sc.get_microphone(speaker.id, include_loopback=True)
        rate = int(getattr(speaker, "samplerate", 0) or 48_000)
        block = int(rate * BLOCK_SECONDS)
        self._recorder = loopback.recorder(samplerate=rate, blocksize=block * 4)
        self._recorder.__enter__()
        self._stop.clear()
        self._thread = threading.Thread(target=self._run, args=(rate, block), name="notes-loopback", daemon=True)
        self._thread.start()
        log.info("PC sound capture started (device=%s)", speaker.name)

    def stop(self) -> None:
        self._stop.set()
        thread, self._thread = self._thread, None
        if thread is not None:
            thread.join(timeout=2.0)
        recorder, self._recorder = self._recorder, None
        if recorder is not None:
            try:
                recorder.__exit__(None, None, None)
            except Exception as exc:
                log.debug("Closing PC sound capture: %s", exc)

    def _run(self, rate: int, block: int) -> None:  # runs on the reader thread
        reblock = Reblocker()
        try:
            while not self._stop.is_set():
                data = self._recorder.record(numframes=block)
                for frame in reblock.add(to_mono_16k(data, rate)):
                    self._post(frame)
        except Exception as exc:
            if not self._stop.is_set():
                self._post(exc)

    def _post(self, item) -> None:
        loop = self._loop
        if loop is None or loop.is_closed():
            return
        try:
            loop.call_soon_threadsafe(self._put, item)
        except RuntimeError:  # the loop closed while we were posting
            pass

    def _put(self, item) -> None:
        if self.queue.full():
            self.queue.get_nowait()  # drop the oldest rather than grow without bound
        self.queue.put_nowait(item)

    async def read(self) -> np.ndarray:
        item = await self.queue.get()
        if isinstance(item, Exception):
            raise item
        return item
