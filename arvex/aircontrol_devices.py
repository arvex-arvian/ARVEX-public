"""Air Control's devices (#1209): the webcam, the hand model, the screen size and the lock check.

`cv2`, `mediapipe` and the model file load only inside `open_real()`, from this PC: nothing is downloaded,
so Air Control starts with the network blocked, and a PC without the optional install imports this file fine.
Frames stay in memory: never logged, saved or sent anywhere. Part of arvex/aircontrol.py.
"""

from __future__ import annotations

import logging
import sys
from collections.abc import Callable
from pathlib import Path
from typing import Any, Protocol

from .airgestures import Point, Rect

log = logging.getLogger(__name__)

FRAME_WIDTH, FRAME_HEIGHT, FPS = 640, 480, 30


class AirSetupError(Exception):
    """Air Control can't start. `kind` is "deps" (mediapipe or opencv missing), "model" (hand model file missing
    or unreadable), "camera" (can't open it) or "desktop" (screen size unknown, i.e. not Windows)."""

    def __init__(self, kind: str) -> None:
        super().__init__(kind)
        self.kind = kind


class Camera(Protocol):
    def read(self) -> tuple[bool, Any]: ...

    def release(self) -> None: ...


class HandModel(Protocol):
    def detect(self, frame: Any, timestamp_ms: int) -> list[Point] | None:
        """The 21 hand points of the first hand in the frame, or None when there is no hand."""
        ...

    def close(self) -> None: ...


Opener = Callable[[int, Path], tuple[Camera, HandModel]]


class _CvCamera:
    def __init__(self, cap: Any) -> None:
        self.cap = cap

    def read(self) -> tuple[bool, Any]:
        return self.cap.read()

    def release(self) -> None:
        self.cap.release()


class _MpHands:
    def __init__(self, cv2: Any, mp: Any, landmarker: Any) -> None:
        self.cv2, self.mp, self.landmarker = cv2, mp, landmarker
        self.last_ms = -1

    def detect(self, frame: Any, timestamp_ms: int) -> list[Point] | None:
        self.last_ms = max(timestamp_ms, self.last_ms + 1)  # MediaPipe needs strictly rising timestamps
        rgb = self.cv2.cvtColor(frame, self.cv2.COLOR_BGR2RGB)
        image = self.mp.Image(image_format=self.mp.ImageFormat.SRGB, data=rgb)
        result = self.landmarker.detect_for_video(image, self.last_ms)
        return [(p.x, p.y) for p in result.hand_landmarks[0]] if result.hand_landmarks else None

    def close(self) -> None:
        self.landmarker.close()


def open_real(index: int, model: Path) -> tuple[Camera, HandModel]:
    """The real webcam and hand model, both from local files. Raises AirSetupError."""
    try:
        import cv2
        import mediapipe as mp
        from mediapipe.tasks import python as mp_tasks
        from mediapipe.tasks.python import vision
    except ImportError as exc:
        raise AirSetupError("deps") from exc
    if not model.is_file():
        raise AirSetupError("model")
    # DirectShow on Windows keeps the camera order the same as ffmpeg's list (ARVEX_WEBCAM_INDEX)
    cap = cv2.VideoCapture(index, cv2.CAP_DSHOW) if sys.platform == "win32" else cv2.VideoCapture(index)
    try:
        if not cap.isOpened():
            raise AirSetupError("camera")
        cap.set(cv2.CAP_PROP_FRAME_WIDTH, FRAME_WIDTH)
        cap.set(cv2.CAP_PROP_FRAME_HEIGHT, FRAME_HEIGHT)
        cap.set(cv2.CAP_PROP_FPS, FPS)
        options = vision.HandLandmarkerOptions(
            base_options=mp_tasks.BaseOptions(model_asset_path=str(model)),
            running_mode=vision.RunningMode.VIDEO, num_hands=1,
            min_hand_detection_confidence=0.6, min_hand_presence_confidence=0.6, min_tracking_confidence=0.5)
        landmarker = vision.HandLandmarker.create_from_options(options)
    except AirSetupError:
        cap.release()
        raise
    except Exception as exc:  # a corrupt or wrong model file: the library raises its own types
        cap.release()
        log.warning("Air Control couldn't load the hand model (%s)", type(exc).__name__)
        raise AirSetupError("model") from exc
    return _CvCamera(cap), _MpHands(cv2, mp, landmarker)


def screen_rect() -> Rect:
    """The whole virtual desktop in physical pixels. Raises AirSetupError("desktop") when it can't be read."""
    from .monitors import list_monitors

    found = list_monitors()
    if not found:
        raise AirSetupError("desktop")
    return Rect(min(m.x for m in found), min(m.y for m in found),
                max(m.x + m.width for m in found), max(m.y + m.height for m in found))


def windows_locked() -> bool:
    """True while the lock screen (or another secure desktop) has the input. Always False off Windows."""
    if sys.platform != "win32":
        return False
    from .notify.presence import windows_locked as locked

    return locked()
