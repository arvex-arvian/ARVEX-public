"""The frame pump: sends the webcam or ARVEX's face to the virtual camera, 30 times a second (#1473).

It runs in a thread of its own. `set_covered()` only flips a flag, so the feed changes on the next frame and
crossfades over 9 frames (300 ms), never through a black or white frame. With no webcam picture (unplugged,
taken by another app) the feed holds the face rather than freezing. The face is drawn only while it is on
screen, so the plain webcam passthrough costs almost nothing.
"""

from __future__ import annotations

import logging
import threading
import time
from collections.abc import Callable
from typing import Protocol

import numpy as np

from .vcam import VirtualCamera
from .webcam import FrameSource

log = logging.getLogger(__name__)

FADE_FRAMES = 9  # 300 ms at 30 fps
STOP_TIMEOUT = 2.0


class Face(Protocol):
    def frame(self, t: float) -> np.ndarray:
        """The face `t` seconds after it came on, the same size as the webcam frames."""
        ...


class FramePump:
    """Owns the webcam stream and the virtual camera from `start()` to `close()`."""

    def __init__(self, source: FrameSource, face: Face, vcam: VirtualCamera, *,
                 fade_frames: int = FADE_FRAMES, clock: Callable[[], float] = time.monotonic) -> None:
        self.source = source
        self.face = face
        self.vcam = vcam
        self.fade_frames = max(1, fade_frames)
        self.clock = clock
        self._covered = False  # set by the event loop, read by the pump thread; no lock: a race only shifts the breath
        self._mix = 0.0  # 0 = webcam, 1 = face
        self._face_from = clock()
        self._stop = threading.Event()
        self._thread: threading.Thread | None = None
        self.failed = False

    @property
    def covered(self) -> bool:
        return self._covered

    def set_covered(self, covered: bool) -> None:
        if covered and not self._covered and self._mix <= 0.0:
            self._face_from = self.clock()  # the face fades in from its breathing low point
        self._covered = covered

    @property
    def running(self) -> bool:
        return self._thread is not None and self._thread.is_alive() and not self.failed

    def step(self) -> np.ndarray:
        """The next frame to send."""
        camera = self.source.latest()
        target = 1.0 if self._covered or camera is None else 0.0
        if self._mix < target:
            self._mix = min(target, self._mix + 1 / self.fade_frames)
        elif self._mix > target:
            self._mix = max(target, self._mix - 1 / self.fade_frames)
        m = self._mix * self._mix * (3 - 2 * self._mix)  # smoothstep
        if m <= 0.0 and camera is not None:
            return camera
        face = self.face.frame(self.clock() - self._face_from)
        if m >= 1.0 or camera is None:
            return face
        return (camera.astype(np.float32) * (1 - m) + face.astype(np.float32) * m).astype(np.uint8)

    def start(self) -> None:
        self._stop.clear()
        self._thread = threading.Thread(target=self._run, name="arvex-meetingport", daemon=True)
        self._thread.start()

    def _run(self) -> None:
        try:
            while not self._stop.is_set():
                self.vcam.send(self.step())
                self.vcam.sleep_until_next_frame()
        except Exception as exc:  # the driver went away, a bad frame: the feed stops, ARVEX goes on
            self.failed = True
            log.warning("Meetingport: the meeting camera stopped (%s)", type(exc).__name__)

    def close(self) -> None:
        """Stop sending, release the virtual camera and the webcam. Idempotent, never raises. Blocks briefly."""
        self._stop.set()
        thread, self._thread = self._thread, None
        if thread is not None and thread is not threading.current_thread():
            thread.join(STOP_TIMEOUT)
        for part in (self.vcam, self.source):
            try:
                part.close()
            except Exception as exc:  # one part failing to close never keeps the other open
                log.warning("Meetingport: couldn't close the %s (%s)", "meeting camera" if part is self.vcam
                            else "webcam", type(exc).__name__)
