"""data/rc_timing.log for scripts/rc_keepwarm.py (#1121, #1835): append a restart line, and read the newest part the
idle rule needs. Moved out of rc_keepwarm.py (#1570, file size guard #1641); it re-exports these names.
"""

from __future__ import annotations

import os
from pathlib import Path

MAX_LOG_BYTES = 256 * 1024  # the timing log is kept to this, then starts afresh (the old one is kept as .1)
TAIL_BYTES = 64 * 1024  # how much of the timing log the idle rule reads


def read_tail(path: Path, size: int = TAIL_BYTES) -> str:
    """The last `size` bytes of the timing log, topped up from the `.1` copy just after it moved. Unreadable: "",
    which the idle rule takes as no evidence, so it refreshes nothing."""
    text = b""
    for part in (path, path.with_name(path.name + ".1")):
        want = size - len(text)
        if want <= 0:
            break
        try:
            with part.open("rb") as log:
                log.seek(max(0, log.seek(0, os.SEEK_END) - want))
                text = log.read(want) + text
        except OSError:
            continue
    return text.decode("utf-8", errors="replace")


def log_timing(path: Path, line: str) -> None:
    """Append one line; a full log moves to .1 first. A write that fails only loses the line."""
    try:
        if path.is_file() and path.stat().st_size > MAX_LOG_BYTES:
            os.replace(path, path.with_name(path.name + ".1"))
        path.parent.mkdir(parents=True, exist_ok=True)
        with path.open("a", encoding="utf-8") as log:
            log.write(line + "\n")
    except OSError:
        pass
