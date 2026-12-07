"""The file skill's methods, as a plain mixin; FilesSkill itself stays in files.py (#1745)."""

from __future__ import annotations

import logging
import time
from collections.abc import Callable

from ..tools import Tool
from . import SkillContext, env_bool, env_str
from .files_change import Recycler, ShellRecycler
from .files_change_core import _Changes
from .files_change_tools import CopyFileTool, DeleteFileTool, MakeFolderTool, MoveFileTool, RenameFileTool
from .files_paths import ExplorerOpener, Opener, clean_roots, default_root_names
from .files_state import LastResults, _State
from .files_tools import FindFilesTool, ReadFileTool, RevealFileTool
from .files_words import _ROOTS_ASK, _SHOW

log = logging.getLogger("arvex.skills.files")  # the old module's name, so log records keep their logger name


class _FilesSkillParts:
    """FilesSkill's methods (#1745)."""

    def __init__(self, roots: list[str] | None = None, opener: Opener | None = None,
                 clock: Callable[[], float] = time.monotonic, recycler: Recycler | None = None, **limits) -> None:
        self._raw_roots, self._opener, self._clock, self._limits = roots, opener, clock, limits
        self._recycler = recycler
        self.state: _State | None = None

    def setup(self, ctx: SkillContext) -> bool:
        if not env_bool("ARVEX_FILE_SEARCH", True):
            log.info("File search is off (ARVEX_FILE_SEARCH)")
            return False
        raw = self._raw_roots
        if raw is None:
            configured = env_str("ARVEX_FILE_ROOTS", "")
            raw = [p for p in configured.split(";") if p.strip()] or default_root_names()
        roots = clean_roots(raw)
        if not roots:
            log.info("File search is off: no usable folders")
            return False
        self.state = _State(roots, self._opener or ExplorerOpener(), LastResults(self._clock), **self._limits)
        return True

    def tools(self) -> list[Tool]:
        if self.state is None:
            return []
        tools: list[Tool] = [FindFilesTool(self.state), RevealFileTool(self.state)]
        if env_bool("ARVEX_FILE_READ", True):
            tools.append(ReadFileTool(self.state))
        else:
            log.info("Reading files is off (ARVEX_FILE_READ)")
        if env_bool("ARVEX_FILE_CHANGES", True):
            changes = _Changes(self.state, self._recycler or ShellRecycler())
            tools += [MoveFileTool(changes), CopyFileTool(changes), RenameFileTool(changes), MakeFolderTool(changes),
                      DeleteFileTool(changes)]
        else:
            log.info("Changing files is off (ARVEX_FILE_CHANGES)")
        return tools

    def match(self, text: str):
        if self.state is None:
            return None
        text = text.strip()
        if _ROOTS_ASK.fullmatch(text):
            return "roots"
        if _SHOW.fullmatch(text) and self.state.last.fresh:
            return "reveal"
        return None

    async def run(self, ctx: SkillContext, request) -> str:
        assert self.state is not None
        if request == "roots":
            labels = [r.name or str(r) for r in self.state.roots]
            return "I can search " + _join(labels) + "."
        return (await self.state.reveal(1)).text


def _join(items: list[str]) -> str:
    return items[0] if len(items) == 1 else ", ".join(items[:-1]) + " and " + items[-1]
