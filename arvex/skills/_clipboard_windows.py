"""The real Windows clipboard adapter (plain ctypes) and `make_adapter()`. Split from clipboard.py (#1748)."""

from __future__ import annotations

import sys
import time

from ._clipboard_adapter import ClipboardAdapter, ClipboardBusy, ClipboardPrivate, UnavailableAdapter
from ._clipboard_text import RETRIES, RETRY_WAIT


def make_adapter() -> ClipboardAdapter:
    if sys.platform != "win32":
        return UnavailableAdapter("not Windows")
    return WindowsClipboardAdapter()


class WindowsClipboardAdapter:  # pragma: no cover  (Windows only; needs a real desktop)
    """The real thing, plain ctypes. Windows-only imports happen inside the methods."""

    CF_UNICODETEXT = 13
    GMEM_MOVEABLE = 0x0002
    HWND_MESSAGE = -3
    PRIVATE_FORMATS = ("ExcludeClipboardContentFromMonitorProcessing",)

    def __init__(self) -> None:
        self._ready = False

    def _api(self):
        import ctypes
        from ctypes import wintypes

        user32, kernel32 = ctypes.windll.user32, ctypes.windll.kernel32
        if not self._ready:  # without these, 64-bit handles are cut to 32 bits
            vp = ctypes.c_void_p
            user32.OpenClipboard.argtypes = [vp]
            user32.OpenClipboard.restype = wintypes.BOOL
            user32.CloseClipboard.restype = wintypes.BOOL
            user32.EmptyClipboard.restype = wintypes.BOOL
            user32.IsClipboardFormatAvailable.argtypes = [wintypes.UINT]
            user32.IsClipboardFormatAvailable.restype = wintypes.BOOL
            user32.GetClipboardData.argtypes = [wintypes.UINT]
            user32.GetClipboardData.restype = vp
            user32.SetClipboardData.argtypes = [wintypes.UINT, vp]
            user32.SetClipboardData.restype = vp
            user32.RegisterClipboardFormatW.argtypes = [wintypes.LPCWSTR]
            user32.RegisterClipboardFormatW.restype = wintypes.UINT
            user32.CreateWindowExW.argtypes = [wintypes.DWORD, wintypes.LPCWSTR, wintypes.LPCWSTR, wintypes.DWORD,
                                               ctypes.c_int, ctypes.c_int, ctypes.c_int, ctypes.c_int, vp, vp, vp, vp]
            user32.CreateWindowExW.restype = vp
            user32.DestroyWindow.argtypes = [vp]
            kernel32.GlobalAlloc.argtypes = [wintypes.UINT, ctypes.c_size_t]
            kernel32.GlobalAlloc.restype = vp
            kernel32.GlobalLock.argtypes = [vp]
            kernel32.GlobalLock.restype = vp
            kernel32.GlobalUnlock.argtypes = [vp]
            kernel32.GlobalFree.argtypes = [vp]
            self._ready = True
        return ctypes, user32, kernel32

    def _open(self, user32, hwnd=None) -> None:
        for attempt in range(RETRIES):
            if user32.OpenClipboard(hwnd):
                return
            if attempt < RETRIES - 1:
                time.sleep(RETRY_WAIT)
        raise ClipboardBusy()

    def read_text(self) -> str | None:
        ctypes, user32, kernel32 = self._api()
        self._open(user32)
        try:
            if self._private(ctypes, user32, kernel32):  # checked while the clipboard is open, so nothing slips in
                raise ClipboardPrivate()
            if not user32.IsClipboardFormatAvailable(self.CF_UNICODETEXT):
                return None
            handle = user32.GetClipboardData(self.CF_UNICODETEXT)
            if not handle:
                return None
            pointer = kernel32.GlobalLock(handle)
            if not pointer:
                return None
            try:
                return ctypes.wstring_at(pointer)
            finally:
                kernel32.GlobalUnlock(handle)
        finally:
            user32.CloseClipboard()

    def _private(self, ctypes, user32, kernel32) -> bool:  # the clipboard must already be open
        for name in self.PRIVATE_FORMATS:
            if user32.IsClipboardFormatAvailable(user32.RegisterClipboardFormatW(name)):
                return True
        history = user32.RegisterClipboardFormatW("CanIncludeInClipboardHistory")
        if user32.IsClipboardFormatAvailable(history):
            handle = user32.GetClipboardData(history)
            pointer = kernel32.GlobalLock(handle) if handle else None
            if pointer:
                try:
                    return ctypes.c_uint32.from_address(pointer).value == 0
                finally:
                    kernel32.GlobalUnlock(handle)
        return False

    def _set_global(self, ctypes, kernel32, user32, fmt: int, data: bytes) -> None:
        handle = kernel32.GlobalAlloc(self.GMEM_MOVEABLE, len(data))
        if not handle:
            raise MemoryError()
        pointer = kernel32.GlobalLock(handle)
        if not pointer:
            kernel32.GlobalFree(handle)
            raise MemoryError()
        ctypes.memmove(pointer, data, len(data))
        kernel32.GlobalUnlock(handle)
        if not user32.SetClipboardData(fmt, handle):
            kernel32.GlobalFree(handle)  # Windows only takes the memory when this succeeds
            raise OSError("SetClipboardData failed")

    def _owned(self, fill) -> None:
        """Open the clipboard with a message-only window (EmptyClipboard then SetClipboardData needs an owner)."""
        ctypes, user32, kernel32 = self._api()
        hwnd = user32.CreateWindowExW(0, "STATIC", "arvex-clipboard", 0, 0, 0, 0, 0,
                                      self.HWND_MESSAGE, None, None, None)
        if not hwnd:
            raise OSError("no message window")
        try:
            self._open(user32, hwnd)
            try:
                if not user32.EmptyClipboard():
                    raise OSError("EmptyClipboard failed")
                fill(ctypes, kernel32, user32)
            finally:
                user32.CloseClipboard()
        finally:
            user32.DestroyWindow(hwnd)

    def write_text(self, text: str) -> None:
        def fill(ctypes, kernel32, user32):
            self._set_global(ctypes, kernel32, user32, self.CF_UNICODETEXT, (text + "\0").encode("utf-16-le"))
            upload = user32.RegisterClipboardFormatW("CanUploadToCloudClipboard")  # keep it off the cloud clipboard
            self._set_global(ctypes, kernel32, user32, upload, (0).to_bytes(4, "little"))

        self._owned(fill)

    def clear(self) -> None:
        self._owned(lambda ctypes, kernel32, user32: None)
