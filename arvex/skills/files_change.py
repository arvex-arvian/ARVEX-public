"""The Recycle Bin, name checks and error lines for changing files (#80) (#1745: moved out of files.py)."""

from __future__ import annotations

import os
import stat
import sys
from pathlib import Path
from typing import Protocol

from .files_search import _plain
from .files_words import (
    _BAD_CHARS,
    _LINK_TAGS,
    _RESERVED,
    EXISTS,
    IN_USE,
    MAX_NAME,
    NO_BIN,
    OTHER_DRIVE,
    RUNNABLE,
    TOO_LONG,
)

# --- changing files (#80) ----------------------------------------------------------------------

class Recycler(Protocol):
    def recycle(self, path: Path) -> None:
        """Send one file to the Recycle Bin. Blocks; raises OSError; never deletes for good."""
        ...


class ShellRecycler:  # pragma: no cover  (Windows only)
    """`SHFileOperationW` with FOF_ALLOWUNDO, only on a local fixed disk, checked afterwards."""

    def recycle(self, path: Path) -> None:
        if sys.platform != "win32":
            raise OSError("The Recycle Bin is only on Windows")
        import ctypes
        from ctypes import wintypes

        drive = os.path.splitdrive(str(path))[0] + "\\"
        if ctypes.windll.kernel32.GetDriveTypeW(drive) != 3:  # DRIVE_FIXED
            raise NoRecycleBin(drive)

        class SHFILEOPSTRUCTW(ctypes.Structure):
            _fields_ = [("hwnd", wintypes.HWND), ("wFunc", wintypes.UINT), ("pFrom", wintypes.LPCWSTR),
                        ("pTo", wintypes.LPCWSTR), ("fFlags", ctypes.c_uint16),
                        ("fAnyOperationsAborted", wintypes.BOOL), ("hNameMappings", ctypes.c_void_p),
                        ("lpszProgressTitle", wintypes.LPCWSTR)]

        fo_delete = 0x3
        flags = 0x40 | 0x10 | 0x4 | 0x400 | 0x4000  # ALLOWUNDO, NOCONFIRMATION, SILENT, NOERRORUI, WANTNUKEWARNING
        op = SHFILEOPSTRUCTW(None, fo_delete, str(path) + "\0", None, flags, False, None, None)
        result = ctypes.windll.shell32.SHFileOperationW(ctypes.byref(op))
        if result != 0 or op.fAnyOperationsAborted or os.path.lexists(path):
            raise OSError("not recycled")


class NoRecycleBin(OSError):
    """The drive has no Recycle Bin (a USB stick, a network drive)."""


def plain_name(text: object) -> str | None:
    """One safe file or folder name, or None: no slashes, colons, reserved names or trailing dot or space."""
    name = str(text or "").strip()
    if not 1 <= len(name) <= MAX_NAME or name in (".", "..") or _BAD_CHARS.search(name):
        return None
    if name.endswith((".", " ")) or _RESERVED.match(name.split(".")[0].strip()):
        return None
    return name


def _keep_extension(old: Path, new: str) -> str | None:
    """The old extension always stays, so a rename can never make a file runnable. A file with no extension
    can't be given a program's one either (None)."""
    ext = old.suffix
    if not ext:
        return None if Path(new).suffix.lower() in RUNNABLE else new
    return new if new.lower().endswith(ext.lower()) else new + ext


def _is_link(path: Path) -> bool:
    try:
        info = os.lstat(path)
    except OSError:
        return True
    return stat.S_ISLNK(info.st_mode) or getattr(info, "st_reparse_tag", 0) in _LINK_TAGS


def _where(label: str, sub: list[str]) -> str:
    return ", ".join([label, *sub])


def _rename_no_replace(src: Path, dst: Path) -> None:
    """Move without ever replacing: Windows' rename refuses an existing target; elsewhere a hard link does."""
    if os.name == "nt":
        os.rename(src, dst)
        return
    os.link(src, dst)  # raises FileExistsError when dst exists
    os.unlink(src)


def _os_error(exc: OSError, name: str) -> str:
    if isinstance(exc, FileExistsError):
        return EXISTS.format(name=_plain(name))
    if isinstance(exc, NoRecycleBin):
        return NO_BIN
    if exc.errno == 18 or getattr(exc, "winerror", None) == 17:  # EXDEV, ERROR_NOT_SAME_DEVICE
        return OTHER_DRIVE
    if isinstance(exc, PermissionError) or getattr(exc, "winerror", None) in (32, 33):
        return IN_USE
    if getattr(exc, "winerror", None) == 206:
        return TOO_LONG
    return "That didn't work, so nothing changed."
