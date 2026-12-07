"""The limited walk that finds files for the file skill (#1745: moved out of files.py)."""

from __future__ import annotations

import os
import re
import time
from collections.abc import Callable
from dataclasses import dataclass
from datetime import date, datetime
from pathlib import Path

from .files_paths import inside_roots
from .files_words import _SKIP_DIRS, MAX_DEPTH, MAX_ENTRIES, MAX_RESULTS, TIME_LIMIT

# --- the limited walk --------------------------------------------------------------------------

@dataclass(frozen=True)
class Hit:
    path: Path
    mtime: float
    label: str  # the root's folder name
    sub: str  # the folder inside the root, "" when directly in it


@dataclass
class Query:
    words: tuple[str, ...] = ()
    exts: frozenset[str] | None = None
    after: float | None = None  # epoch seconds, inclusive
    before: float | None = None  # epoch seconds, exclusive

    def accepts(self, name: str, mtime: float) -> bool:
        low = name.casefold()
        if any(w not in low for w in self.words):
            return False
        if self.exts is not None and os.path.splitext(low)[1] not in self.exts:
            return False
        return (self.after is None or mtime >= self.after) and (self.before is None or mtime < self.before)


def _hidden(entry: os.DirEntry) -> bool:
    if entry.name.startswith(".") or entry.name.casefold() in _SKIP_DIRS:
        return True
    try:
        return bool(getattr(entry.stat(follow_symlinks=False), "st_file_attributes", 0) & 0x2)  # FILE_ATTRIBUTE_HIDDEN
    except OSError:
        return True


def search(roots: list[Path], query: Query, *, max_entries: int = MAX_ENTRIES, max_depth: int = MAX_DEPTH,
           time_limit: float = TIME_LIMIT, clock: Callable[[], float] = time.monotonic,
           cancelled: Callable[[], bool] = lambda: False) -> tuple[list[Hit], bool]:
    """Matches (newest first, at most MAX_RESULTS) and whether a limit cut the search short."""
    deadline = clock() + time_limit
    scanned = 0
    hits: list[Hit] = []
    partial = False
    for root in roots:
        stack: list[tuple[Path, int]] = [(root, 0)]
        while stack:
            if scanned >= max_entries or clock() > deadline or cancelled():
                return _newest(hits), True
            folder, depth = stack.pop()
            try:
                with os.scandir(folder) as it:
                    entries = list(it)
            except OSError:  # unreadable folder: skip it, carry on
                continue
            for entry in entries:
                scanned += 1
                if scanned > max_entries or (scanned % 256 == 0 and (clock() > deadline or cancelled())):
                    return _newest(hits), True  # one huge folder must not run past the limits
                try:
                    if entry.is_symlink():
                        continue
                    if entry.is_dir(follow_symlinks=False):
                        # inside_roots catches junctions, which are not symlinks on Python 3.10
                        if depth < max_depth and not _hidden(entry) and inside_roots(entry.path, [root]):
                            stack.append((Path(entry.path), depth + 1))
                        elif depth >= max_depth:
                            partial = True
                        continue
                    if not entry.is_file(follow_symlinks=False):
                        continue
                    mtime = entry.stat(follow_symlinks=False).st_mtime
                except OSError:
                    continue
                if query.accepts(entry.name, mtime):
                    rel = folder.relative_to(root)
                    hits.append(Hit(Path(entry.path), mtime, root.name or str(root),
                                    "" if str(rel) == "." else str(rel)))
    return _newest(hits), partial


def _newest(hits: list[Hit]) -> list[Hit]:
    return sorted(hits, key=lambda h: h.mtime, reverse=True)[:MAX_RESULTS]


def _day(text: object) -> date | None:
    try:
        return datetime.strptime(str(text).strip(), "%Y-%m-%d").date()
    except ValueError:
        return None


def _plain(name: str) -> str:
    """A file name safe to put in one line: no control characters, not too long."""
    return re.sub(r"[\x00-\x1f\x7f|]", " ", name)[:80]
