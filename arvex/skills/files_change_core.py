"""Checks, acts, the safe copy and the base tool for the file-changing tools (#1745: moved out of files.py)."""

from __future__ import annotations

import asyncio
import logging
import os
import shutil
from collections.abc import Callable
from pathlib import Path

from ..tools import Tier, Tool, ToolResult
from .files_change import Recycler, _is_link, _os_error, _where, plain_name
from .files_paths import inside_roots
from .files_search import _plain
from .files_state import _State
from .files_words import (
    _OFFLINE_ATTRS,
    CANCELLED,
    CLOUD_ONLY,
    COPY_CHUNK,
    COPY_TOO_BIG,
    MAX_COPY_BYTES,
    MAX_RESULTS,
    MAX_SUBFOLDERS,
    NO_RESULT,
    NOT_YOURS,
    ONLY_FILES,
)

log = logging.getLogger("arvex.skills.files")  # the old module's name, so log records keep their logger name


class _Changes:
    """The checks and the acts, shared by the five tools. Every check runs again right before acting."""

    def __init__(self, state: _State, recycler: Recycler) -> None:
        self.state, self.recycler = state, recycler

    @property
    def labels(self) -> list[str]:
        return [r.name or str(r) for r in self.state.roots]

    def source(self, item: object) -> Path | str:
        """The file at `item` of the latest search, re-checked, or the sentence to say."""
        try:
            path = self.state.last.get(int(item))  # type: ignore[arg-type]
        except (TypeError, ValueError, OverflowError):
            return "Which number?"
        if path is None:
            return NO_RESULT
        if _is_link(path):
            return NOT_YOURS
        safe = inside_roots(path, self.state.roots)
        if safe is None:
            return NOT_YOURS
        if not safe.is_file():
            return ONLY_FILES
        return safe

    def folder(self, to: object, subfolder: object) -> tuple[Path, str] | str:
        """An existing folder and how to say it ("Documents, Invoices"), or the sentence to say."""
        label = str(to or "").strip().casefold()
        root = next((r for r in self.state.roots if (r.name or str(r)).casefold() == label), None)
        if root is None:
            return NOT_YOURS
        subs = subfolder if isinstance(subfolder, list) else ([] if subfolder in (None, "") else [subfolder])
        names = [plain_name(s) for s in subs[:MAX_SUBFOLDERS + 1]]
        if len(names) > MAX_SUBFOLDERS or any(n is None for n in names):
            return NOT_YOURS
        target = root.joinpath(*names)  # type: ignore[arg-type]
        safe = inside_roots(target, self.state.roots)
        if safe is None or _is_link(target) or not safe.is_dir():
            return "I can't find that folder in " + _where(root.name or str(root), [n for n in names if n]) + "."
        return safe, _where(root.name or str(root), [n for n in names if n])  # type: ignore[misc]

    def name_of(self, item: object) -> str | None:
        found = self.source(item)
        return None if isinstance(found, str) else _plain(found.name)

    def check_after(self, path: Path, tool: str) -> None:
        if inside_roots(path, self.state.roots) is None:
            log.warning("%s: the result is not inside the folders", tool)

    async def act(self, fn: Callable[[], str], name: str, cancelled: asyncio.Event) -> ToolResult:
        if cancelled.is_set():
            return ToolResult(CANCELLED, ok=False)
        try:
            return ToolResult(await asyncio.to_thread(fn))
        except _Stop as stop:
            return ToolResult(stop.message, ok=False)
        except OSError as exc:
            log.warning("A file change failed (%s)", type(exc).__name__)
            return ToolResult(_os_error(exc, name), ok=False)


class _Stop(Exception):
    def __init__(self, message: str) -> None:
        super().__init__(message)
        self.message = message


def _copy(src: Path, dst: Path, cancelled: Callable[[], bool]) -> None:
    """Into a new file only (`xb`), in chunks; a cancel or a failure removes the part we made."""
    info = src.stat()
    if info.st_size > MAX_COPY_BYTES:
        raise _Stop(COPY_TOO_BIG)
    if getattr(info, "st_file_attributes", 0) & _OFFLINE_ATTRS:
        raise _Stop(CLOUD_ONLY)
    with open(dst, "xb") as out:
        try:
            with open(src, "rb") as inp:
                while chunk := inp.read(COPY_CHUNK):
                    if cancelled():
                        raise _Stop(CANCELLED)
                    out.write(chunk)
        except BaseException:
            out.close()
            os.unlink(dst)
            raise
    shutil.copystat(src, dst)


class _ChangeTool(Tool):
    tier = Tier.CONFIRM
    untrusted = False  # fixed lines with names and folder labels
    irreversible = False  # the file can be moved back, or restored from the Recycle Bin
    timeout = 5.0

    def __init__(self, changes: _Changes) -> None:
        self.changes = changes
        self.input_schema = self.schema(changes.labels)

    @staticmethod
    def schema(labels: list[str]) -> dict:
        raise NotImplementedError

    def precheck(self, args: dict) -> str | None:
        if "item" in self.input_schema["properties"]:
            found = self.changes.source(args.get("item", 1))
            if isinstance(found, str):
                return found
        if "to" in self.input_schema["properties"]:
            found = self.changes.folder(args.get("to"), args.get("subfolder"))
            if isinstance(found, str):
                return found
        return None


def _item() -> dict:
    return {"type": "integer", "minimum": 1, "maximum": MAX_RESULTS,
            "description": "the number from the latest find_files search"}


def _to(labels: list[str]) -> dict:
    return {"to": {"type": "string", "enum": labels, "description": "one of the allowed folders"},
            "subfolder": {"type": "array", "items": {"type": "string"}, "maxItems": MAX_SUBFOLDERS,
                          "description": "existing folders inside it, outermost first, one name each"}}
