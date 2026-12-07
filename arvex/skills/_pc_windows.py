"""Picking the PC adapter, and the real Windows one: COM, WMI and user32 calls on this PC (#1748)."""

from __future__ import annotations

import contextlib
import logging
import sys

from ._pc_adapter import PcAdapter, PcUnavailable, UnavailableAdapter
from ._pc_numbers import _clamp
from ._pc_text import CANT, NO_SPEAKER, MediaKey

log = logging.getLogger("arvex.skills.pc")  # the name it logged under before the split (#1748)


def make_adapter() -> PcAdapter:
    if sys.platform != "win32":
        return UnavailableAdapter("not Windows")
    try:
        import pycaw.pycaw  # noqa: F401
    except ImportError:
        return UnavailableAdapter("pycaw is not installed")
    return WindowsPcAdapter()


class WindowsPcAdapter:  # pragma: no cover  (Windows only; needs a real desktop)
    """The real thing. Windows-only imports happen inside the methods, so Linux can import this file."""

    _VK = {"play_pause": 0xB3, "next": 0xB0, "previous": 0xB1}

    @staticmethod
    @contextlib.contextmanager
    def _com():
        import comtypes

        comtypes.CoInitialize()
        try:
            yield
        finally:
            comtypes.CoUninitialize()

    def _endpoint(self):
        from ctypes import POINTER, cast

        import comtypes
        from pycaw.pycaw import AudioUtilities, IAudioEndpointVolume

        try:
            speakers = AudioUtilities.GetSpeakers()  # looked up on every call: headphones change it
            interface = speakers.Activate(IAudioEndpointVolume._iid_, comtypes.CLSCTX_ALL, None)
            return cast(interface, POINTER(IAudioEndpointVolume))
        except Exception as e:  # COMError, no output device, a changed pycaw API
            raise PcUnavailable(NO_SPEAKER) from e

    def volume(self) -> tuple[int, bool]:
        with self._com():
            ep = self._endpoint()
            return round(ep.GetMasterVolumeLevelScalar() * 100), bool(ep.GetMute())

    def set_volume(self, percent: int) -> None:
        with self._com():
            self._endpoint().SetMasterVolumeLevelScalar(_clamp(percent) / 100, None)

    def set_mute(self, muted: bool) -> None:
        with self._com():
            self._endpoint().SetMute(1 if muted else 0, None)

    def media_key(self, key: MediaKey) -> None:
        from ..winput import KEYEVENTF_KEYUP, send_keys

        vk = self._VK[key]
        if not send_keys([(vk, 0, 0), (vk, 0, KEYEVENTF_KEYUP)]):  # key down, key up
            raise PcUnavailable(CANT)

    @staticmethod
    def _wmi():
        from comtypes.client import CreateObject

        return CreateObject("WbemScripting.SWbemLocator").ConnectServer(".", r"root\wmi")

    def brightness(self) -> int | None:
        with self._com():
            try:
                for monitor in self._wmi().ExecQuery("SELECT CurrentBrightness FROM WmiMonitorBrightness"):
                    return int(monitor.CurrentBrightness)
            except Exception:  # desktops and external monitors have no WMI brightness
                log.debug("Brightness not readable", exc_info=True)
            return None

    def set_brightness(self, percent: int) -> bool:
        with self._com():
            try:
                done = False
                for method in self._wmi().ExecQuery("SELECT * FROM WmiMonitorBrightnessMethods"):
                    method.WmiSetBrightness(0, _clamp(percent))
                    done = True
                return done
            except Exception:
                log.debug("Brightness not settable", exc_info=True)
                return False

    def lock(self) -> None:
        import ctypes

        if not ctypes.windll.user32.LockWorkStation():
            raise PcUnavailable(CANT)

    def sleep(self) -> None:
        import ctypes

        ctypes.windll.powrprof.SetSuspendState(False, False, False)

    def shutdown(self) -> None:
        """Planned power-off. Never EWX_FORCE, so an app with unsaved work can still stop it."""
        import ctypes
        from ctypes import wintypes

        class LuidAndAttributes(ctypes.Structure):
            _fields_ = [("Luid", ctypes.c_int64), ("Attributes", wintypes.DWORD)]

        class TokenPrivileges(ctypes.Structure):
            _fields_ = [("Count", wintypes.DWORD), ("Privileges", LuidAndAttributes * 1)]

        kernel, advapi, user = ctypes.windll.kernel32, ctypes.windll.advapi32, ctypes.windll.user32
        kernel.GetCurrentProcess.restype = wintypes.HANDLE
        token = wintypes.HANDLE()
        luid = ctypes.c_int64()
        if not advapi.OpenProcessToken(kernel.GetCurrentProcess(), 0x28, ctypes.byref(token)):  # adjust | query
            raise PcUnavailable(CANT)
        try:
            if not advapi.LookupPrivilegeValueW(None, "SeShutdownPrivilege", ctypes.byref(luid)):
                raise PcUnavailable(CANT)
            privileges = TokenPrivileges(1, (LuidAndAttributes * 1)(LuidAndAttributes(luid.value, 2)))
            advapi.AdjustTokenPrivileges(token, False, ctypes.byref(privileges), 0, None, None)
        finally:
            kernel.CloseHandle(token)
        # EWX_SHUTDOWN | EWX_POWEROFF, with SHTDN_REASON_FLAG_PLANNED
        if not user.ExitWindowsEx(0x01 | 0x08, 0x80000000):
            raise PcUnavailable(CANT)
