"""The move, copy, rename, new-folder and delete tools of the file skill (#80) (#1745: moved out of files.py)."""

from __future__ import annotations

import os
from collections.abc import Callable
from pathlib import Path

from ..tools import Tier, ToolContext, ToolResult
from .files_change import NoRecycleBin, _keep_extension, plain_name
from .files_change_core import _ChangeTool, _copy, _item, _Stop, _to
from .files_search import _plain
from .files_words import BAD_NAME, BIN_FAILED, RUNNABLE_NAME


class _MoveOrCopy(_ChangeTool):
    verb = "move"
    done = "Moved"

    @staticmethod
    def schema(labels: list[str]) -> dict:
        return {"type": "object", "properties": {"item": _item(), **_to(labels)}, "required": ["item", "to"]}

    def describe(self, args: dict) -> str | None:
        name = self.changes.name_of(args.get("item", 1))
        found = self.changes.folder(args.get("to"), args.get("subfolder"))
        if name is None or isinstance(found, str):
            return None
        return f"{self.verb} {name} to {found[1]}"

    async def run(self, args: dict, ctx: ToolContext) -> ToolResult:
        src = self.changes.source(args.get("item", 1))
        if isinstance(src, str):
            return ToolResult(src, ok=False)
        found = self.changes.folder(args.get("to"), args.get("subfolder"))
        if isinstance(found, str):
            return ToolResult(found, ok=False)
        folder, where = found
        dst = folder / src.name

        def go() -> str:
            self.apply(src, dst, ctx.cancelled.is_set)
            self.changes.check_after(dst, self.name)
            return f"{self.done} {_plain(src.name)} to {where}."

        return await self.changes.act(go, src.name, ctx.cancelled)

    def apply(self, src: Path, dst: Path, cancelled: Callable[[], bool]) -> None:
        from . import files  # _rename_no_replace read on the old module, where tests patch it (#1745)
        if os.path.normcase(str(src.parent)) == os.path.normcase(str(dst.parent)):
            raise _Stop("It's already there.")
        files._rename_no_replace(src, dst)


class MoveFileTool(_MoveOrCopy):
    name = "move_file"
    description = ("Move a file from the latest find_files search (item 1 to 5) into one of the allowed folders, "
                   "optionally into existing subfolders. Never overwrites. Files only, not folders. Asks first.")


class CopyFileTool(_MoveOrCopy):
    name = "copy_file"
    description = ("Copy a file from the latest find_files search (item 1 to 5) into one of the allowed folders, "
                   "optionally into existing subfolders. Never overwrites. Files only. Asks first.")
    verb = "copy"
    done = "Copied"
    timeout = 60.0

    def apply(self, src: Path, dst: Path, cancelled: Callable[[], bool]) -> None:
        _copy(src, dst, cancelled)


class RenameFileTool(_ChangeTool):
    name = "rename_file"
    description = ("Rename a file from the latest find_files search (item 1 to 5). new_name is one plain name; "
                   "the file keeps its extension. Never overwrites. Asks first.")

    @staticmethod
    def schema(labels: list[str]) -> dict:
        return {"type": "object", "properties": {"item": _item(), "new_name": {"type": "string"}},
                "required": ["item", "new_name"]}

    def precheck(self, args: dict) -> str | None:
        return super().precheck(args) or (None if plain_name(args.get("new_name")) else BAD_NAME)

    def _target(self, src: Path, args: dict) -> str | None:
        name = plain_name(args.get("new_name"))
        return None if name is None else _keep_extension(src, name)

    def describe(self, args: dict) -> str | None:
        src = self.changes.source(args.get("item", 1))
        new = None if isinstance(src, str) else self._target(src, args)
        return None if new is None else f"rename {_plain(src.name)} to {_plain(new)}"  # type: ignore[union-attr]

    async def run(self, args: dict, ctx: ToolContext) -> ToolResult:
        src = self.changes.source(args.get("item", 1))
        if isinstance(src, str):
            return ToolResult(src, ok=False)
        new = self._target(src, args)
        if new is None:
            return ToolResult(RUNNABLE_NAME if plain_name(args.get("new_name")) else BAD_NAME, ok=False)
        dst = src.parent / new

        def go() -> str:
            from . import files  # _rename_no_replace read on the old module, where tests patch it (#1745)
            if new == src.name:
                raise _Stop("It already has that name.")
            files._rename_no_replace(src, dst)
            self.changes.check_after(dst, self.name)
            return f"Renamed {_plain(src.name)} to {_plain(new)}."

        return await self.changes.act(go, new, ctx.cancelled)


class MakeFolderTool(_ChangeTool):
    name = "make_folder"
    description = ("Make a new folder called name inside one of the allowed folders, optionally inside existing "
                   "subfolders. Asks first.")

    @staticmethod
    def schema(labels: list[str]) -> dict:
        return {"type": "object", "properties": {**_to(labels), "name": {"type": "string"}},
                "required": ["to", "name"]}

    def precheck(self, args: dict) -> str | None:
        return super().precheck(args) or (None if plain_name(args.get("name")) else BAD_NAME)

    def describe(self, args: dict) -> str | None:
        name = plain_name(args.get("name"))
        found = self.changes.folder(args.get("to"), args.get("subfolder"))
        if name is None or isinstance(found, str):
            return None
        return f"make a folder called {_plain(name)} in {found[1]}"

    async def run(self, args: dict, ctx: ToolContext) -> ToolResult:
        name = plain_name(args.get("name"))
        if name is None:
            return ToolResult(BAD_NAME, ok=False)
        found = self.changes.folder(args.get("to"), args.get("subfolder"))
        if isinstance(found, str):
            return ToolResult(found, ok=False)
        folder, where = found

        def go() -> str:
            os.mkdir(folder / name)
            self.changes.check_after(folder / name, self.name)
            return f"Made the folder {_plain(name)} in {where}."

        return await self.changes.act(go, name, ctx.cancelled)


class DeleteFileTool(_ChangeTool):
    name = "delete_file"
    description = ("Send a file from the latest find_files search (item 1 to 5) to the Recycle Bin. Never deletes "
                   "for good. Needs the user's strong yes.")
    tier = Tier.STRONG

    @staticmethod
    def schema(labels: list[str]) -> dict:
        return {"type": "object", "properties": {"item": _item()}, "required": ["item"]}

    def describe(self, args: dict) -> str | None:
        name = self.changes.name_of(args.get("item", 1))
        return None if name is None else f"send {name} to the Recycle Bin"

    async def run(self, args: dict, ctx: ToolContext) -> ToolResult:
        src = self.changes.source(args.get("item", 1))
        if isinstance(src, str):
            return ToolResult(src, ok=False)

        def go() -> str:
            try:
                self.changes.recycler.recycle(src)
            except NoRecycleBin:
                raise
            except OSError:
                raise _Stop(BIN_FAILED) from None
            if os.path.lexists(src):
                raise _Stop(BIN_FAILED)
            return f"Sent {_plain(src.name)} to the Recycle Bin."

        return await self.changes.act(go, src.name, ctx.cancelled)
