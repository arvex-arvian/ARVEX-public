"""The OBS virtual camera, through pyvirtualcam (GPLv2, so optional: `requirements-meetingport.txt`).

pyvirtualcam is imported only when Meetingport starts, so ARVEX runs without it. The camera Meet lists is
"OBS Virtual Camera"; OBS 26 or newer installs its driver.
"""

from __future__ import annotations

from typing import Protocol

import numpy as np


class VcamMissing(Exception):
    """The virtual camera can't be opened: pyvirtualcam or the OBS camera driver is missing, or it is in use."""


class VirtualCamera(Protocol):
    """What the pump needs from a virtual camera. pyvirtualcam.Camera has exactly these."""

    def send(self, frame: np.ndarray) -> None:
        """One RGB frame, height x width x 3, uint8."""
        ...

    def sleep_until_next_frame(self) -> None: ...

    def close(self) -> None: ...


def open_obs_camera(width: int, height: int, fps: int) -> VirtualCamera:  # pragma: no cover  (needs the driver)
    """The OBS virtual camera at this size. Raises VcamMissing."""
    try:
        import pyvirtualcam
    except ImportError as exc:
        raise VcamMissing("pyvirtualcam is not installed") from exc
    try:
        return pyvirtualcam.Camera(width, height, fps, fmt=pyvirtualcam.PixelFormat.RGB, backend="obs")
    except Exception as exc:  # RuntimeError: driver missing or the camera already in use by OBS itself
        raise VcamMissing(type(exc).__name__) from exc
