"""Disk watch's Docker helpers (#1856, moved out of disk_watch.py as in #1642): what Docker uses, the space its
disk file takes on C:, and the safe prunes. disk_watch imports them back, so `disk_watch.<name>` still works.
"""
from __future__ import annotations

import os
import pathlib
import subprocess
import sys

HERE = pathlib.Path(__file__).resolve().parent
NO_WINDOW = getattr(subprocess, "CREATE_NO_WINDOW", 0)
PRUNES = [
    ["builder", "prune", "-f", "--filter", "until=72h"],
    ["image", "prune", "-f"],  # dangling images only (no -a)
]
UNITS = {"B": 1, "KB": 1e3, "MB": 1e6, "GB": 1e9, "TB": 1e12}


def parse_size(text: str) -> float:
    """"1.5GB" -> bytes; raises ValueError for anything else."""
    digits = text.rstrip("BKMGTbkmgt")
    return float(digits) * UNITS[text[len(digits):].upper()]


def docker_bytes() -> int | None:
    """Space Docker uses, from `docker system df` (images, containers, volumes, build cache)."""
    try:
        r = subprocess.run(["docker", "system", "df", "--format", "{{.Size}}"], capture_output=True, text=True,
                           timeout=30, creationflags=NO_WINDOW)
    except (subprocess.TimeoutExpired, OSError):
        return None
    if r.returncode:
        return None
    total = 0.0
    for word in r.stdout.split():
        try:
            total += parse_size(word)
        except (ValueError, KeyError):
            continue
    return int(total) or None


def on_disk(path: pathlib.Path) -> int:
    """Bytes the file really takes on its drive. A sparse file takes less than its size, and only what it takes
    comes back to C: when it is compacted. Raises OSError when it can't be read."""
    if sys.platform == "win32":
        import ctypes  # noqa: PLC0415 - Windows only
        from ctypes import wintypes  # noqa: PLC0415

        get = ctypes.WinDLL("kernel32", use_last_error=True).GetCompressedFileSizeW
        get.argtypes = [wintypes.LPCWSTR, ctypes.POINTER(wintypes.DWORD)]
        get.restype = wintypes.DWORD
        high = wintypes.DWORD(0)
        low = get(str(path), ctypes.byref(high))
        if low == 0xFFFFFFFF and ctypes.get_last_error():
            raise OSError(ctypes.get_last_error(), "GetCompressedFileSizeW failed", str(path))
        return high.value << 32 | low
    st = os.stat(path)
    blocks = getattr(st, "st_blocks", None)
    return st.st_size if blocks is None else min(st.st_size, blocks * 512)


def docker_file(path: pathlib.Path | None = None) -> int | None:
    """Space Docker's disk file takes on C: (shrink.VHDX unless given), or None when it can't be read."""
    if path is None:
        try:
            if str(HERE) not in sys.path:
                sys.path.insert(0, str(HERE))
            import shrink  # noqa: PLC0415 - sits next to this file; one place knows where the file is

            path = shrink.VHDX
        except Exception:  # noqa: BLE001 - a missing copy of shrink.py only leaves this place unmeasured
            return None
    if path is None:  # LOCALAPPDATA not set
        return None
    try:
        return on_disk(path)
    except OSError:
        return None


def docker_run(args: list[str]) -> bool:
    try:
        r = subprocess.run(["docker", *args], capture_output=True, text=True, timeout=120, creationflags=NO_WINDOW)
    except (subprocess.TimeoutExpired, OSError):
        return False
    return r.returncode == 0


def prune(run=docker_run) -> int:
    """Runs the safe prunes. Returns how many worked; one failing doesn't stop the other."""
    return sum(bool(run(args)) for args in PRUNES)
