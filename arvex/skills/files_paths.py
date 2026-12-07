"""The one path check, the search roots and the Explorer opener for the file skill (#1745: moved out of files.py)."""

from __future__ import annotations

import logging
import os
import re
import subprocess
import sys
from pathlib import Path
from typing import Protocol

from .files_words import _SPLIT, _UNC

log = logging.getLogger("arvex.skills.files")  # the old module's name, so log records keep their logger name


# --- the one path check -----------------------------------------------------------------------

def _norm(p: str | os.PathLike) -> str:
    return os.path.normcase(os.fspath(p))


def _within(path: str, root: str) -> bool:
    """Both arguments already normcased and resolved."""
    try:
        return os.path.commonpath([path, root]) == root
    except ValueError:  # a different drive, or a mix of absolute and relative
        return False


def _suspicious(text: str) -> bool:
    """Spellings that are never a plain local path: UNC and device prefixes, `..`, streams, NUL."""
    if "\0" in text or text.startswith(_UNC) or not os.path.isabs(text):
        return True
    _, tail = os.path.splitdrive(text)
    if ":" in tail:  # NTFS alternate data stream, or a stray colon
        return True
    return ".." in _SPLIT.split(text)


def inside_roots(path: str | os.PathLike, roots: list[Path]) -> Path | None:
    """The resolved path if it is really inside a root (symlinks and junctions followed), else None."""
    text = os.fspath(path)
    if _suspicious(text):
        return None
    try:
        real = os.path.realpath(text, strict=True)
    except (OSError, ValueError, RuntimeError):  # missing, unreadable, or a symlink loop
        return None
    resolved = _norm(real)
    if any(_within(resolved, _norm(root)) for root in roots):
        return Path(real)
    return None


def _usable_root(raw: str) -> Path | None:
    """A root from the settings, resolved, or None (logged) when it can't be a safe local folder."""
    text = raw.strip().strip('"')
    if not text or _suspicious(text):
        log.warning("File search root ignored (not an absolute local folder)")
        return None
    if os.name == "nt" and not re.match(r"^[A-Za-z]:[\\/]", text):
        log.warning("File search root ignored (not on a local drive letter)")
        return None
    try:
        real = Path(os.path.realpath(text, strict=True))
    except (OSError, ValueError, RuntimeError):
        log.warning("File search root ignored (missing or unreadable)")
        return None
    if not real.is_dir() or _suspicious(str(real)):
        log.warning("File search root ignored (not a folder)")
        return None
    return real


def clean_roots(raw: list[str]) -> list[Path]:
    """Usable roots, with duplicates and roots inside another root dropped."""
    found: list[Path] = []
    for item in raw:
        root = _usable_root(item)
        if root is not None and root not in found:
            found.append(root)
    return [r for r in found if not any(o != r and _within(_norm(r), _norm(o)) for o in found)]


def default_root_names() -> list[str]:
    """Desktop, Documents and Downloads. OneDrive-redirected folders come from the known-folder lookup."""
    names = []
    for label in ("Desktop", "Documents", "Downloads"):
        known = _known_folder(label) if sys.platform == "win32" else None
        names.append(str(known or Path.home() / label))
    return names


def _known_folder(label: str) -> Path | None:  # pragma: no cover  (Windows only)
    import ctypes
    import uuid
    from ctypes import wintypes

    ids = {"Desktop": "B4BFCC3A-DB2C-424C-B029-7FE99A87C641",
           "Documents": "FDD39AD0-238F-46AF-ADB4-6C85480369C7",
           "Downloads": "374DE290-123F-4565-9164-39C4925E467B"}

    class GUID(ctypes.Structure):
        _fields_ = [("a", wintypes.DWORD), ("b", wintypes.WORD), ("c", wintypes.WORD), ("d", ctypes.c_ubyte * 8)]

    try:
        raw = uuid.UUID(ids[label]).bytes_le
        guid = GUID.from_buffer_copy(raw)
        out = ctypes.c_wchar_p()
        shell = ctypes.windll.shell32
        if shell.SHGetKnownFolderPath(ctypes.byref(guid), 0, None, ctypes.byref(out)) != 0:
            return None
        try:
            return Path(out.value) if out.value else None
        finally:
            ctypes.windll.ole32.CoTaskMemFree(out)
    except (OSError, AttributeError, ValueError):
        return None


# --- the opener -------------------------------------------------------------------------------

class Opener(Protocol):
    def reveal(self, path: Path) -> None:
        """Show the file selected in Explorer. Blocks, so callers use asyncio.to_thread. Raises OSError."""
        ...


class ExplorerOpener:  # pragma: no cover  (Windows only; needs a real desktop)
    """`explorer.exe /select,<path>` with an argument list and no shell. Never opens the file itself."""

    def reveal(self, path: Path) -> None:
        if sys.platform != "win32":
            raise OSError("Explorer is only on Windows")
        explorer = Path(os.environ.get("SystemRoot", r"C:\Windows")) / "explorer.exe"
        # Explorer exits with 1 even when it worked, so the exit code is ignored on purpose.
        subprocess.run([str(explorer), f"/select,{path}"], shell=False, timeout=10,
                       creationflags=0x08000000)  # CREATE_NO_WINDOW
