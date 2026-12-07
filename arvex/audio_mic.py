# Microphone capture into asyncio, and decoding a recording to 16 kHz mono. Part of arvex/audio.py (#1728).
# Code that opens the mic looks `Microphone` up through `arvex.audio`, so tests that patch it there still reach it.

from __future__ import annotations

import asyncio
import logging
import time

import numpy as np

from .audio_devices import _parse_device
from .audio_frames import DECODE_TIMEOUT, FRAME_SAMPLES, SAMPLE_RATE

log = logging.getLogger("arvex.audio")


class Microphone:
    """Streams 30 ms float32 frames from the default (or chosen) input device into asyncio."""

    def __init__(self, device: str | int | None = None) -> None:
        self.device = _parse_device(device)
        self.queue: asyncio.Queue[tuple[float, np.ndarray]] = asyncio.Queue(maxsize=400)
        self._stream = None
        self._loop: asyncio.AbstractEventLoop | None = None
        # Muted frames still arrive, marked, so echo cancelling keeps the mic's timing: each restart of the
        # stream lands a little differently, and the canceller then needs seconds to catch up (#799).
        self.muted = False
        self.last_time: float | None = None  # when the frame read() last returned finished arriving
        self.last_ignored = False  # the frame read() last returned came while muted, or was skipped
        self._count = 0  # frames put in the queue so far
        self._skip_through = 0  # frames up to this one are skipped (see skip_queued)

    def start(self) -> None:
        import sounddevice as sd  # imported lazily so tests run without PortAudio

        self._loop = asyncio.get_running_loop()
        self._stream = sd.InputStream(
            samplerate=SAMPLE_RATE,
            channels=1,
            dtype="float32",
            blocksize=FRAME_SAMPLES,
            device=self.device,
            callback=self._callback,
        )
        self._stream.start()
        log.info("Microphone started (device=%s)", self.device if self.device is not None else "default")

    def stop(self) -> None:
        if self._stream is not None:
            self._stream.stop()
            self._stream.close()
            self._stream = None

    def _callback(self, indata, frames, time_info, status) -> None:  # runs on the audio thread
        if status:
            log.debug("Microphone status: %s", status)
        if self._loop is None:
            return
        frame = indata[:, 0].copy()
        # Timed here, for echo cancelling
        self._loop.call_soon_threadsafe(self._put, (time.monotonic(), frame, self.muted))

    def _put(self, item: tuple[float, np.ndarray, bool]) -> None:
        if self.queue.full():
            self.queue.get_nowait()  # drop the oldest frame rather than block the audio thread
        self._count += 1
        self.queue.put_nowait((*item, self._count))

    def drain(self) -> None:
        while not self.queue.empty():
            self.queue.get_nowait()

    def skip_queued(self) -> None:
        """Like drain, but the frames still come out of read(), marked ignored, so their timing is kept."""
        self._skip_through = self._count

    async def read(self) -> np.ndarray:
        """The next frame. Check `last_ignored`: a muted or skipped frame is only for echo cancelling."""
        self.last_time, frame, muted, number = await self.queue.get()
        self.last_ignored = muted or number <= self._skip_through
        return frame


def decode_audio(data: bytes) -> np.ndarray:
    """A recording (the phone's AAC in MP4 or WebM, or a text-to-speech clip) as 16 kHz mono float32.

    Uses the ffmpeg from imageio-ffmpeg, like the voice presets. A temporary file, not a pipe,
    because an iPhone's MP4 keeps its index at the end. Raises OSError if ffmpeg can't read it.
    """
    import subprocess
    import tempfile
    from pathlib import Path

    from .voices import ffmpeg_path

    exe = ffmpeg_path()
    if exe is None:
        raise OSError("ffmpeg isn't installed (pip install imageio-ffmpeg)")
    with tempfile.TemporaryDirectory(prefix="arvex-audio-") as folder:
        source = Path(folder) / "voice"
        source.write_bytes(data)
        try:
            done = subprocess.run([exe, "-hide_banner", "-loglevel", "error", "-i", str(source), "-vn",
                                   "-f", "f32le", "-ac", "1", "-ar", str(SAMPLE_RATE), "pipe:1"],
                                  capture_output=True, timeout=DECODE_TIMEOUT, check=False)
        except subprocess.TimeoutExpired as exc:
            raise OSError("ffmpeg took too long reading the recording") from exc
    if done.returncode != 0:
        raise OSError(f"ffmpeg couldn't read the recording (exit code {done.returncode})")
    return np.frombuffer(done.stdout, dtype=np.float32)
