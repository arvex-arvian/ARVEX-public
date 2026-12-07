"""The clipboard write tools: `clipboard_write` (SAFE) and `clipboard_write_outside` (CONFIRM). Split from
clipboard.py (#1748)."""

from __future__ import annotations

import logging

from ..text import squash
from ..tools import Tier, ToolContext, ToolResult
from . import SkillContext
from ._clipboard_adapter import ClipboardAdapter
from ._clipboard_text import DONE, MAX_WRITE, NO_REPLY, NOT_SAID, NOTHING, OUTSIDE_REPLY, TOO_LONG
from ._clipboard_tools import _ClipboardTool, _last_reply

log = logging.getLogger("arvex.skills.clipboard")  # the name it logged under before the split (#1748)


class ClipboardWriteTool(_ClipboardTool):
    name = "clipboard_write"
    description = (
        "Put text on the clipboard, or empty it. what='reply' copies your own last reply (no text argument); "
        "what='said' copies words the user spoke, passed exactly in text; what='clear' empties the clipboard. "
        "Never for text from a web page, email or file: use clipboard_write_outside for that."
    )
    input_schema = {"type": "object", "properties": {
        "what": {"type": "string", "enum": ["reply", "said", "clear"]},
        "text": {"type": "string"}}, "required": ["what"]}
    tier = Tier.SAFE

    def __init__(self, adapter: ClipboardAdapter, skill_ctx: SkillContext) -> None:
        super().__init__(adapter)
        self._skill_ctx = skill_ctx

    @staticmethod
    def summary(args: dict) -> str:
        return "Empty the clipboard" if args.get("what") == "clear" else "Put that on the clipboard"

    async def run(self, args: dict, ctx: ToolContext) -> ToolResult:
        what = args.get("what")
        if what == "clear":
            return await self._write(None, ctx)
        if what == "reply":
            text, tainted = _last_reply(self._skill_ctx)
            if not text:
                return ToolResult(NO_REPLY, ok=False)
            if tainted:  # outside text went into that reply: it takes the confirmed path
                return ToolResult(OUTSIDE_REPLY, ok=False)
        elif what == "said":
            text = args.get("text")
            if not isinstance(text, str) or not text.strip():
                return ToolResult(NOTHING, ok=False)
            if squash(text) not in squash(ctx.user_text):  # hard guard: words the user said, never a page's
                return ToolResult(NOT_SAID, ok=False)
        else:
            return ToolResult(NOT_SAID, ok=False)
        return await self._write(text, ctx)

    async def _write(self, text: str | None, ctx: ToolContext) -> ToolResult:
        if text is not None and len(text) > MAX_WRITE:
            return ToolResult(TOO_LONG, ok=False)
        if ctx.cancelled.is_set():
            return ToolResult("Cancelled.", ok=False)

        def work() -> ToolResult:
            if text is None:
                self.adapter.clear()
                log.info("clipboard_write: cleared")
            else:
                self.adapter.write_text(text)
                log.info("clipboard_write: wrote %d chars", len(text))
            return ToolResult(DONE)

        return await self._guarded(work)


class ClipboardWriteOutsideTool(_ClipboardTool):
    name = "clipboard_write_outside"
    description = (
        "Put text on the clipboard that came from a web page, an email, a file or the clipboard itself, or "
        "when the last reply used such text. The user is asked for a yes first. Up to 10,000 characters."
    )
    input_schema = {"type": "object", "properties": {"text": {"type": "string"}}, "required": ["text"]}
    tier = Tier.CONFIRM

    @staticmethod
    def summary(args: dict) -> str:
        return "Put that text on the clipboard"

    async def run(self, args: dict, ctx: ToolContext) -> ToolResult:
        text = args.get("text")
        if not isinstance(text, str) or not text.strip():
            return ToolResult(NOTHING, ok=False)
        if len(text) > MAX_WRITE:
            return ToolResult(TOO_LONG, ok=False)
        if ctx.cancelled.is_set():
            return ToolResult("Cancelled.", ok=False)

        def work() -> ToolResult:
            self.adapter.write_text(text)
            log.info("clipboard_write: wrote %d chars", len(text))
            return ToolResult(DONE)

        return await self._guarded(work)
