"""The real webcam as a live stream: ffmpeg (DirectShow) writes raw RGB frames to a pipe (#1473).

A reader thread keeps only the newest frame, so frames never queue and the feed doesn't fall behind. Frames
live in memory only: never logged, saved or sent anywhere. `close()` kills ffmpeg, so Windows releases the
webcam and its light goes off. While Meetingport holds the webcam, the camera tool (#97) takes its photo from
`shared_frame()` instead of opening the device a second time, which most webcams refuse.
"""

from __future__ import annotations

import logging
import subprocess
import sys
import threading
import time
from collections.abc import Callable
from typing import IO, Any, Protocol

import numpy as np

from ..tools.camera import CameraError, find_video_device

log = logging.getLogger(__name__)

WIDTH, HEIGHT, FPS = 1280, 720, 30
START_TIMEOUT = 5.0  # seconds for the first frame of one attempt (driver warm-up)
CLOSE_TIMEOUT = 2.0
# Ask the camera for 720p30 first; a camera that can't do it gets its own size, scaled and cropped to 16:9.
_ATTEMPTS = (("-video_size", f"{WIDTH}x{HEIGHT}", "-framerate", str(FPS)), ())


class WebcamMissing(Exception):
    """The webcam can't be opened: no ffmpeg, no camera at that index, or another app holds it."""


class FrameSource(Protocol):
    def latest(self) -> np.ndarray | None:
        """The newest frame (HEIGHT x WIDTH x 3, RGB, uint8), or None when there is no picture."""
        ...

    def close(self) -> None: ...


_shared: FrameSource | None = None


def share(source: FrameSource | None) -> None:
    """Meetingport holds the webcam (`source`), or gave it back (None)."""
    global _shared
    _shared = source


def shared_frame() -> np.ndarray | None:
    """The newest webcam frame while Meetingport holds the webcam, else None."""
    source = _shared
    return source.latest() if source is not None else None


def ffmpeg_args(exe: str, device: str, extra: tuple[str, ...]) -> list[str]:
    """The ffmpeg command for one webcam: raw RGB at WIDTH x HEIGHT on stdout. An argument list, never a shell."""
    fit = (f"scale={WIDTH}:{HEIGHT}:force_original_aspect_ratio=increase,crop={WIDTH}:{HEIGHT}")
    return [exe, "-hide_banner", "-loglevel", "error", "-fflags", "nobuffer", "-f", "dshow", *extra,
            "-i", f"video={device}", "-vf", fit, "-pix_fmt", "rgb24", "-f", "rawvideo", "pipe:1"]


def _popen(args: list[str]) -> Any:  # pragma: no cover  (starts a real ffmpeg)
    flags = getattr(subprocess, "CREATE_NO_WINDOW", 0) if sys.platform == "win32" else 0
    return subprocess.Popen(args, stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL,
                            creationflags=flags)


def _ffmpeg() -> str | None:
    from ..voices import ffmpeg_path

    return ffmpeg_path()


class FfmpegStream:
    """One webcam, open from `open()` until `close()`."""

    def __init__(self, index: int = 0, *, popen: Callable[[list[str]], Any] = _popen,
                 ffmpeg: Callable[[], str | None] = _ffmpeg,
                 find_device: Callable[[str, int], str] = find_video_device,
                 start_timeout: float = START_TIMEOUT) -> None:
        self.index = index
        self._popen = popen
        self._ffmpeg = ffmpeg
        self._find_device = find_device
        self.start_timeout = start_timeout
        self._proc: Any = None
        self._thread: threading.Thread | None = None
        self._stop = threading.Event()
        self._got = threading.Event()
        self._latest: np.ndarray | None = None

    def open(self) -> None:
        """Start the webcam and wait for its first frame. Raises WebcamMissing. Blocks: call it in a thread."""
        exe = self._ffmpeg()
        if exe is None:
            raise WebcamMissing("ffmpeg is missing")
        try:
            device = self._find_device(exe, self.index)
        except CameraError as exc:
            raise WebcamMissing(str(exc)) from exc
        for extra in _ATTEMPTS:
            self._start(ffmpeg_args(exe, device, extra))
            deadline = time.monotonic() + self.start_timeout
            while time.monotonic() < deadline and self._thread is not None and self._thread.is_alive():
                if self._got.wait(0.05):
                    log.info("Meetingport: webcam %d open", self.index)
                    return
            if self._got.is_set():  # the first frame came just as the reader ended
                return
            self.close()
        raise WebcamMissing("no picture (busy, blocked or unplugged)")

    def _start(self, args: list[str]) -> None:
        self._stop.clear()
        self._got.clear()
        try:
            self._proc = self._popen(args)
        except OSError as exc:
            raise WebcamMissing(type(exc).__name__) from exc
        self._thread = threading.Thread(target=self._read, args=(self._proc.stdout,), name="arvex-webcam",
                                        daemon=True)
        self._thread.start()

    def _read(self, pipe: IO[bytes]) -> None:
        size = WIDTH * HEIGHT * 3
        try:
            while not self._stop.is_set():
                data = pipe.read(size)
                if not data or len(data) < size:
                    break
                self._latest = np.frombuffer(data, dtype=np.uint8).reshape(HEIGHT, WIDTH, 3)
                self._got.set()
        except (OSError, ValueError):  # the pipe closed under us while stopping
            pass
        if not self._stop.is_set() and self._got.is_set():
            log.warning("Meetingport: the webcam stopped sending pictures (unplugged or taken by another app)")
        self._latest = None

    def latest(self) -> np.ndarray | None:
        return self._latest

    @property
    def alive(self) -> bool:
        return self._thread is not None and self._thread.is_alive()

    def close(self) -> None:
        """Stop ffmpeg so Windows releases the webcam. Idempotent, never raises."""
        self._stop.set()
        proc, self._proc = self._proc, None
        if proc is not None:
            try:
                proc.kill()
                proc.wait(timeout=CLOSE_TIMEOUT)
            except (OSError, subprocess.TimeoutExpired) as exc:
                log.warning("Meetingport: ffmpeg didn't stop cleanly (%s)", type(exc).__name__)
            try:
                if proc.stdout is not None:
                    proc.stdout.close()
            except OSError:
                pass
        thread, self._thread = self._thread, None
        if thread is not None and thread is not threading.current_thread():
            thread.join(CLOSE_TIMEOUT)
        self._latest = None
