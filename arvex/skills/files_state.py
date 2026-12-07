"""What the last search found and the state the file tools share (#1745: moved out of files.py)."""

from __future__ import annotations

import asyncio
import logging
import stat
import subprocess
import time
from collections.abc import Callable
from pathlib import Path

from ..tools import ToolResult
from .files_paths import Opener, inside_roots
from .files_read import Unreadable
from .files_search import _plain
from .files_words import (
    _OFFLINE_ATTRS,
    CLOUD_ONLY,
    DAMAGED,
    EMPTY,
    FRESH_SECONDS,
    LOCKED,
    MAX_RESULTS,
    NO_EXPLORER,
    NO_RESULT,
    NOT_IN_FOLDERS,
    NOT_READABLE_TYPE,
    READ_CHAR_BUDGET,
    READABLE,
    TOO_BIG,
)

log = logging.getLogger("arvex.skills.files")  # the old module's name, so log records keep their logger name


# --- what the last search found -------------------------------------------------------------

class LastResults:
    """The resolved paths of the latest search, in memory only. Each search replaces them."""

    def __init__(self, clock: Callable[[], float] = time.monotonic) -> None:
        self._clock = clock
        self._paths: list[Path] = []
        self._at = 0.0

    def set(self, paths: list[Path]) -> None:
        self._paths, self._at = list(paths[:MAX_RESULTS]), self._clock()

    @property
    def fresh(self) -> bool:
        return bool(self._paths) and self._clock() - self._at <= FRESH_SECONDS

    def get(self, item: int) -> Path | None:
        if not self.fresh or not 1 <= item <= len(self._paths):
            return None
        return self._paths[item - 1]


class _State:
    """What both tools and the skill share."""

    def __init__(self, roots: list[Path], opener: Opener, last: LastResults, **limits) -> None:
        self.roots, self.opener, self.last, self.limits = roots, opener, last, limits

    async def reveal(self, item: int) -> ToolResult:
        path = self.last.get(item)
        if path is None:
            return ToolResult(NO_RESULT, ok=False)
        safe = inside_roots(path, self.roots)  # again: it may have become a link since the search
        if safe is None:
            return ToolResult("That file isn't in your folders any more.", ok=False)
        try:
            await asyncio.to_thread(self.opener.reveal, safe)
        except (OSError, subprocess.SubprocessError):
            return ToolResult(NO_EXPLORER, ok=False)
        return ToolResult("Shown in Explorer.")

    async def read(self, path: Path, cancelled: Callable[[], bool]) -> ToolResult:
        """The text of one file, or the sentence to say about why not. Only reads."""
        from . import files  # MAX_READ_BYTES, extract_text read on the old module, where tests patch them (#1745)
        safe = inside_roots(path, self.roots)  # again: it may have become a link since the search
        if safe is None:
            return ToolResult(NOT_IN_FOLDERS, ok=False)
        if safe.suffix.lower() not in READABLE:
            return ToolResult(NOT_READABLE_TYPE, ok=False)
        try:
            info = safe.stat()
        except OSError:
            return ToolResult(DAMAGED, ok=False)
        if not stat.S_ISREG(info.st_mode):
            return ToolResult(NOT_READABLE_TYPE, ok=False)
        if info.st_size > files.MAX_READ_BYTES:
            return ToolResult(TOO_BIG, ok=False)
        if getattr(info, "st_file_attributes", 0) & _OFFLINE_ATTRS:
            return ToolResult(CLOUD_ONLY, ok=False)
        try:
            got = await asyncio.to_thread(files.extract_text, safe, READ_CHAR_BUDGET, cancelled)
        except Unreadable as exc:
            return ToolResult(exc.message, ok=False)
        except PermissionError:
            return ToolResult(LOCKED, ok=False)
        except Exception as exc:  # a damaged file can break a parser in any way; only the type is logged
            log.warning("Reading a file failed (%s)", type(exc).__name__)
            return ToolResult(DAMAGED, ok=False)
        if not got.text:
            return ToolResult(EMPTY, ok=False)
        kind = safe.suffix.lower().lstrip(".")
        if got.pages_total is not None:
            kind += f", {got.pages_total} pages, read {got.pages_read}"
        note = " | only the first part was read" if got.trimmed else ""
        return ToolResult(f"File: {_plain(safe.name)} | {kind}{note}\n{got.text}")
