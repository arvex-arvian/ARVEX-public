"""Is the PC playing sound (a video, music)? Used to be stricter about unknown voices (#253).

`MediaProbe.playing()` never blocks: it answers from a flag a background thread keeps up to date.
`None` means "can't tell", and the caller then uses its normal threshold. Nothing here records
or sends audio: it only reads how loud the speakers are, as one number.
"""

from __future__ import annotations

import contextlib
import logging
import sys
import threading
import time
from collections.abc import Callable
from typing import Protocol

log = logging.getLogger(__name__)

POLL_SECONDS = 0.25
PEAK_LEVEL = 0.02  # speaker peak (0 to 1) above which something is playing
HOLD_SECONDS = 2.0  # "playing" stays true this long after the last loud moment


class MediaProbe(Protocol):
    def playing(self) -> bool | None: ...


class NoMedia:
    """Used where the PC's sound can't be read: always "can't tell"."""

    def playing(self) -> bool | None:
        return None


class WindowsMediaProbe:
    """Polls the default output device's peak meter (pycaw, already a dependency) in a daemon thread.

    `ignore()` says ARVEX itself is speaking: those moments don't count, because ARVEX's voice plays on the
    same device. Any COM error turns the probe into "can't tell".
    """

    def __init__(self, ignore: Callable[[], bool] = lambda: False, clock: Callable[[], float] = time.monotonic,
                 read_peak: Callable[[], float] | None = None) -> None:
        self._ignore = ignore
        self._clock = clock
        self._read_peak = read_peak
        self._last_loud: float | None = None
        self._broken = False
        self._stop = threading.Event()
        self._thread: threading.Thread | None = None

    def start(self) -> None:
        if self._thread is None:
            self._thread = threading.Thread(target=self._run, name="arvex-media-probe", daemon=True)
            self._thread.start()

    def stop(self) -> None:
        self._stop.set()

    def playing(self) -> bool | None:
        if self._broken or self._thread is None:
            return None
        last = self._last_loud
        return last is not None and self._clock() - last <= HOLD_SECONDS

    def _run(self) -> None:
        try:
            with self._com():
                read = self._read_peak or self._open_meter()
                while not self._stop.wait(POLL_SECONDS):
                    if self._ignore():
                        continue
                    if read() > PEAK_LEVEL:
                        self._last_loud = self._clock()
        except Exception as exc:  # COM error, no output device, a changed pycaw API
            self._broken = True
            log.info("Can't read what the PC is playing (%s); using the normal voice threshold.", type(exc).__name__)

    @staticmethod
    @contextlib.contextmanager
    def _com():  # pragma: no cover  (Windows only)
        try:
            import comtypes
        except ImportError:
            yield
            return
        comtypes.CoInitialize()
        try:
            yield
        finally:
            comtypes.CoUninitialize()

    @staticmethod
    def _open_meter() -> Callable[[], float]:  # pragma: no cover  (Windows only; needs a real sound device)
        from ctypes import POINTER, cast

        import comtypes
        from pycaw.pycaw import AudioUtilities, IAudioMeterInformation

        speakers = AudioUtilities.GetSpeakers()
        interface = speakers.Activate(IAudioMeterInformation._iid_, comtypes.CLSCTX_ALL, None)
        meter = cast(interface, POINTER(IAudioMeterInformation))
        return lambda: float(meter.GetPeakValue())


def make_probe(ignore: Callable[[], bool] = lambda: False) -> MediaProbe:
    """The real probe on Windows with pycaw, else one that can't tell. Already started."""
    if sys.platform != "win32":
        return NoMedia()
    try:
        import pycaw.pycaw  # noqa: F401
    except ImportError:
        return NoMedia()
    probe = WindowsMediaProbe(ignore)  # pragma: no cover  (Windows only)
    probe.start()  # pragma: no cover
    return probe  # pragma: no cover
