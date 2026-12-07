"""The PC's per-app volumes for the TV duck (#85), split out of `arvex/tvduck.py` (#1731).

`from arvex.tvduck import X` keeps working for every name here. `make_volumes` stays in `tvduck.py`.
"""

from __future__ import annotations

import contextlib
import os
from typing import Protocol


class SessionVolumes(Protocol):
    """The PC's per-app volumes. Every call blocks (COM on Windows); tests use a fake."""

    def others(self) -> list[tuple[str, float, bool]]:
        """(key, level 0 to 1, muted) for every app playing on the PC except ARVEX. Key: "chrome.exe:1234"."""
        ...

    def set(self, key: str, level: float) -> None: ...


class NoSessions:
    """Used where the app volumes can't be read: there is nothing to turn down."""

    def others(self) -> list[tuple[str, float, bool]]:
        return []

    def set(self, key: str, level: float) -> None:
        return None


class WindowsSessionVolumes:  # pragma: no cover  (Windows only; needs a real sound device)
    """pycaw's audio sessions on the default output device. Windows-only imports happen inside the methods."""

    def __init__(self) -> None:
        self._mine = {os.getpid()}

    @staticmethod
    @contextlib.contextmanager
    def _com():
        import comtypes

        comtypes.CoInitialize()  # once per call, in the worker thread that makes it
        try:
            yield
        finally:
            comtypes.CoUninitialize()

    def _arvex_pids(self) -> set[int]:
        """ARVEX and every process it started (the face's WebView2), looked up each time: they come and go."""
        import psutil

        pids = set(self._mine)
        with contextlib.suppress(psutil.Error):
            pids.update(p.pid for p in psutil.Process(os.getpid()).children(recursive=True))
        return pids

    def _sessions(self):
        import psutil
        from pycaw.pycaw import AudioUtilities

        mine = self._arvex_pids()
        count: dict[str, int] = {}
        for session in AudioUtilities.GetAllSessions():
            try:
                process = session.Process
                if process is None or session.ProcessId in mine:  # the system sounds session has no process
                    continue
                key = f"{process.name()}:{session.ProcessId}"
                count[key] = count.get(key, 0) + 1
                if count[key] > 1:
                    key += f"#{count[key]}"  # several sessions in one process each keep their own level
            except psutil.Error:  # the app closed while being listed: skip it, not the whole duck
                continue
            yield key, session.SimpleAudioVolume

    def others(self) -> list[tuple[str, float, bool]]:
        found = []
        with self._com():
            for key, volume in self._sessions():
                try:
                    found.append((key, float(volume.GetMasterVolume()), bool(volume.GetMute())))
                except Exception:  # COMError: that one session went away; the others still count
                    continue
        return found

    def set(self, key: str, level: float) -> None:
        with self._com():
            for found, volume in self._sessions():
                if found == key:
                    volume.SetMasterVolume(min(1.0, max(0.0, level)), None)
