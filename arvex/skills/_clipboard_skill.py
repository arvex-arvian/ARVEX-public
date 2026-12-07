"""The clipboard skill's setup, tools and spoken commands, as a mixin of `ClipboardSkill`. Split from clipboard.py
(#1748)."""

from __future__ import annotations

import logging

from ..tools import Tool
from . import SkillContext
from ._clipboard_adapter import UnavailableAdapter
from ._clipboard_text import _CLEAR, _COPY_THAT, _COPY_WORDS, _REFERENCES, CANT, DONE, MAX_REQUEST, NO_REPLY, NO_YES
from ._clipboard_tools import ClipboardReadTool, _last_reply
from ._clipboard_windows import make_adapter
from ._clipboard_write import ClipboardWriteOutsideTool, ClipboardWriteTool

log = logging.getLogger("arvex.skills.clipboard")  # the name it logged under before the split (#1748)


class _SkillMixin:
    """`setup`, `tools`, `match` and `run` of `ClipboardSkill`."""

    def setup(self, ctx: SkillContext) -> bool:
        self._ctx = ctx
        if self.adapter is None:
            self.adapter = make_adapter()
        if isinstance(self.adapter, UnavailableAdapter):
            log.info("The clipboard is unavailable here (%s); the tools will say so", self.adapter.why)
        return True

    def tools(self) -> list[Tool]:
        if self.adapter is None:
            self.adapter = make_adapter()
        ctx = self._ctx or SkillContext()
        return [ClipboardReadTool(self.adapter), ClipboardWriteTool(self.adapter, ctx),
                ClipboardWriteOutsideTool(self.adapter)]

    def match(self, text: str):
        """(what, said) for "copy that", "copy 'X' to the clipboard" and "clear the clipboard"; else None.

        "summarise / read / what's on my clipboard" is left to Claude, which calls clipboard_read.
        """
        t = text.strip()
        if len(t) > MAX_REQUEST:
            return None
        if _COPY_THAT.fullmatch(t):
            return "reply", None, t
        if _CLEAR.fullmatch(t):
            return "clear", None, t
        m = _COPY_WORDS.fullmatch(t)
        if m:
            words = (m.group("quoted") or m.group("plain") or "").strip()
            if words and words.casefold() not in _REFERENCES:
                return "said", words, t
        return None

    async def run(self, ctx: SkillContext, request) -> str:
        what, words, said = request
        brain = getattr(ctx.assistant, "brain", None)
        if brain is None:
            return CANT
        name, args = "clipboard_write", {"what": what}
        if what == "said":
            args["text"] = words
        elif what == "reply":
            reply, tainted = _last_reply(ctx)
            if not reply:
                return NO_REPLY
            if tainted:  # the reply used outside text: ask for a spoken yes
                name, args = "clipboard_write_outside", {"text": reply}
        text, ok = await brain.call_tool(name, args, said, speaker=ctx.speaker)  # same gate and log as Claude's calls
        if ok:
            return DONE
        if text.startswith("Error: not allowed"):  # the gate said no
            return brain.voice_lock_refusal() or NO_YES
        if text.startswith("Error: tools are paused"):
            return "Tools are paused."
        return "That didn't work." if text.startswith("Error:") else text
