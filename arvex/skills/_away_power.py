"""Away mode's power plan access through powrprof (moved out of `away_mode.py`, #1751).

Integers in, integers out, no subprocess, no command line. Off Windows every call raises `PowerUnavailable`.
"""

from __future__ import annotations

import sys
from typing import Protocol

SUB_SLEEP = "238c9fa8-0aad-41ed-83f4-97be242c8f20"
STANDBY = "29f6c1db-86da-48c5-9fdb-f2b67b1f44da"
HIBERNATE = "9d7815a6-7ee4-497e-8888-515a05f02364"
SETTINGS = {"standby_ac": STANDBY, "hibernate_ac": HIBERNATE}


class PowerUnavailable(Exception):
    """This machine can't change power settings (not Windows)."""


class PowerAdapter(Protocol):
    """Blocking calls; the skill runs them with asyncio.to_thread."""

    def active_scheme(self) -> str: ...  # GUID of the active power plan
    def read_ac(self, scheme: str, setting: str) -> int: ...  # seconds, 0 = never
    def write_ac(self, scheme: str, setting: str, seconds: int) -> None: ...  # then re-applies the plan if active


class UnavailablePowerAdapter:
    def _no(self, *args, **kwargs):
        raise PowerUnavailable("not Windows")

    active_scheme = read_ac = write_ac = _no


def make_adapter() -> PowerAdapter:
    return WindowsPowerAdapter() if sys.platform == "win32" else UnavailablePowerAdapter()


class WindowsPowerAdapter:  # pragma: no cover  (Windows only)
    """powrprof.dll through ctypes: the same persisted setting powercfg changes, without parsing its text."""

    @staticmethod
    def _api():
        import ctypes
        import uuid
        from ctypes import wintypes

        class GUID(ctypes.Structure):
            _fields_ = [("Data1", wintypes.DWORD), ("Data2", wintypes.WORD), ("Data3", wintypes.WORD),
                        ("Data4", ctypes.c_ubyte * 8)]

        def guid(text: str) -> GUID:
            raw = uuid.UUID(text).bytes_le
            g = GUID()
            ctypes.memmove(ctypes.byref(g), raw, 16)
            return g

        return ctypes, wintypes, GUID, guid, ctypes.windll.powrprof  # type: ignore[attr-defined]

    def active_scheme(self) -> str:
        import uuid

        ctypes, _, GUID, _, powrprof = self._api()
        pointer = ctypes.POINTER(GUID)()
        if powrprof.PowerGetActiveScheme(None, ctypes.byref(pointer)) != 0:
            raise OSError("PowerGetActiveScheme failed")
        try:
            return str(uuid.UUID(bytes_le=ctypes.string_at(pointer, 16)))
        finally:
            ctypes.windll.kernel32.LocalFree(pointer)  # type: ignore[attr-defined]

    def read_ac(self, scheme: str, setting: str) -> int:
        ctypes, wintypes, _, guid, powrprof = self._api()
        value = wintypes.DWORD()
        s, sub, key = guid(scheme), guid(SUB_SLEEP), guid(setting)
        if powrprof.PowerReadACValueIndex(None, ctypes.byref(s), ctypes.byref(sub), ctypes.byref(key),
                                          ctypes.byref(value)) != 0:
            raise OSError("PowerReadACValueIndex failed")
        return int(value.value)

    def write_ac(self, scheme: str, setting: str, seconds: int) -> None:
        ctypes, _, _, guid, powrprof = self._api()
        s, sub, key = guid(scheme), guid(SUB_SLEEP), guid(setting)
        if powrprof.PowerWriteACValueIndex(None, ctypes.byref(s), ctypes.byref(sub), ctypes.byref(key),
                                           int(seconds)) != 0:
            raise OSError("PowerWriteACValueIndex failed")
        if self.active_scheme() == scheme and powrprof.PowerSetActiveScheme(None, ctypes.byref(s)) != 0:
            raise OSError("PowerSetActiveScheme failed")
