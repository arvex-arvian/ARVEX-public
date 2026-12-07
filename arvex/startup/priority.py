"""ARVEX's own process priority on Windows (#1451, #2129).

Above normal, so a busy PC doesn't make ARVEX slow to hear and answer; child processes (browser, voice, CLI) inherit
it. It only ever changes ARVEX's own process.

#2129: "Couldn't raise ARVEX's priority" was logged at every start. The cause was in the call, not in Windows:
`GetCurrentProcess()` returns the pseudo-handle -1, and with ctypes' default types the 64-bit HANDLE was cut to a
32-bit int on the way back in, so `SetPriorityClass` got an invalid handle (Windows error 6) every time. The calls now
have their real Windows types, and when Windows does say no, the warning names its error number, once.
"""

from __future__ import annotations

import logging
import sys
from typing import Any

log = logging.getLogger("arvex")

ABOVE_NORMAL_PRIORITY = 0x8000  # Windows ABOVE_NORMAL_PRIORITY_CLASS
_warned = False


def kernel32() -> Any:
    """kernel32 with the three calls typed as Windows declares them, and the last error kept per call."""
    import ctypes
    from ctypes import wintypes

    kernel = ctypes.WinDLL("kernel32", use_last_error=True)
    kernel.GetCurrentProcess.restype = wintypes.HANDLE
    kernel.GetCurrentProcess.argtypes = ()
    kernel.SetPriorityClass.restype = wintypes.BOOL
    kernel.SetPriorityClass.argtypes = (wintypes.HANDLE, wintypes.DWORD)
    kernel.GetPriorityClass.restype = wintypes.DWORD
    kernel.GetPriorityClass.argtypes = (wintypes.HANDLE,)
    return kernel


def raise_priority(kernel: Any = None, last_error=None) -> bool:
    """Above normal for this process. True when it is; a refusal is one warning with Windows' error number.

    Never raises: main calls it unguarded, and a priority problem must not stop start-up.
    """
    if kernel is None:
        if sys.platform != "win32":
            log.debug("No process priority here (not Windows)")
            return False
        import ctypes

        last_error = ctypes.get_last_error
    try:
        if kernel is None:
            kernel = kernel32()
        if kernel.SetPriorityClass(kernel.GetCurrentProcess(), ABOVE_NORMAL_PRIORITY):
            return True
    except OSError as exc:
        _warn_once(str(exc))
        return False
    code = last_error() if last_error is not None else 0
    _warn_once("access denied: a job or policy holds ARVEX's priority" if code == 5 else f"Windows error {code}")
    return False


def _warn_once(why: str) -> None:
    global _warned
    if not _warned:
        _warned = True
        log.warning("Couldn't raise ARVEX's priority (%s); it runs at normal priority", why)
