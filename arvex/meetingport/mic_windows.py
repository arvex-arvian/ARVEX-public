"""The real microphone mutes on Windows with pycaw, and `make_mixer` that picks them (#1473).

Moved out of `mic.py` (#1739), which imports them back.
"""

from __future__ import annotations

import contextlib
import os
import sys

from .mic_types import CaptureMixer, NoMixer


class WindowsCaptureMixer:  # pragma: no cover  (Windows only; needs a real microphone)
    """pycaw's microphone sessions and devices. Windows-only imports happen inside the methods."""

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

    @staticmethod
    def _devices():
        import comtypes
        from pycaw.constants import CLSID_MMDeviceEnumerator
        from pycaw.pycaw import IMMDeviceEnumerator

        enumerator = comtypes.CoCreateInstance(CLSID_MMDeviceEnumerator, IMMDeviceEnumerator,
                                               comtypes.CLSCTX_INPROC_SERVER)
        found = enumerator.EnumAudioEndpoints(1, 1)  # eCapture, DEVICE_STATE_ACTIVE
        for i in range(found.GetCount()):
            yield found.Item(i)

    def _arvex_pids(self) -> set[int]:
        import psutil

        pids = set(self._mine)
        with contextlib.suppress(psutil.Error):
            pids.update(p.pid for p in psutil.Process(os.getpid()).children(recursive=True))
        return pids

    def _sessions(self, apps: tuple[str, ...]):
        from ctypes import POINTER, cast

        import psutil
        from comtypes import CLSCTX_ALL
        from pycaw.pycaw import IAudioSessionControl2, IAudioSessionManager2, ISimpleAudioVolume

        mine = self._arvex_pids()
        count: dict[str, int] = {}
        for device in self._devices():
            manager = cast(device.Activate(IAudioSessionManager2._iid_, CLSCTX_ALL, None),
                           POINTER(IAudioSessionManager2))
            sessions = manager.GetSessionEnumerator()
            for j in range(sessions.GetCount()):
                try:
                    control = sessions.GetSession(j).QueryInterface(IAudioSessionControl2)
                    pid = control.GetProcessId()
                    if not pid or pid in mine:
                        continue
                    name = psutil.Process(pid).name().lower()
                    if name not in apps:
                        continue
                    key = f"{name}:{pid}"
                    count[key] = count.get(key, 0) + 1
                    if count[key] > 1:
                        key += f"#{count[key]}"
                    yield key, control.QueryInterface(ISimpleAudioVolume)
                except Exception:  # noqa: BLE001 - psutil.Error or COMError: that session went away
                    continue

    def app_sessions(self, apps: tuple[str, ...]) -> list[tuple[str, bool]]:
        with self._com():
            return [(key, bool(volume.GetMute())) for key, volume in self._sessions(apps)]

    def set_app_mute(self, key: str, muted: bool) -> None:
        name = key.split(":", 1)[0]
        with self._com():
            for found, volume in self._sessions((name,)):
                if found == key:
                    volume.SetMute(int(muted), None)
                    return
        raise OSError("that microphone session has closed")

    def _endpoint_volumes(self):
        from ctypes import POINTER, cast

        from comtypes import CLSCTX_ALL
        from pycaw.pycaw import IAudioEndpointVolume

        for device in self._devices():
            volume = cast(device.Activate(IAudioEndpointVolume._iid_, CLSCTX_ALL, None), POINTER(IAudioEndpointVolume))
            yield str(device.GetId()), volume

    def endpoints(self) -> list[tuple[str, bool]]:
        with self._com():
            return [(device, bool(volume.GetMute())) for device, volume in self._endpoint_volumes()]

    def set_endpoint_mute(self, device: str, muted: bool) -> None:
        with self._com():
            for found, volume in self._endpoint_volumes():
                if found == device:
                    volume.SetMute(int(muted), None)
                    return
        raise OSError("that microphone is gone")


def make_mixer() -> CaptureMixer:
    """The real microphone mutes on Windows with pycaw, else none."""
    if sys.platform != "win32":
        return NoMixer()
    try:
        import pycaw.pycaw  # noqa: F401
    except ImportError:
        return NoMixer()
    return WindowsCaptureMixer()  # pragma: no cover  (Windows only)
