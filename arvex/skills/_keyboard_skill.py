"""`setup`, `tools`, `match` and `run` of `KeyboardSkill`, as a mixin. Split from keyboard.py (#1748)."""

from __future__ import annotations

import logging
import re

from ..handover_assistant import handover_for
from ..tools import Tool
from . import SkillContext
from ._keyboard_text import CANT, DONE, NO_YES
from ._keyboard_tools import PressKeysTool, TypeTextTool
from ._keyboard_types import UnavailableAdapter
from ._keyboard_windows import make_adapter
from ._keyboard_words import _PRESS_CMD, _TYPE, parse_combo

log = logging.getLogger("arvex.skills.keyboard")  # the logger name from before the split


class _KeyboardMixin:
    """Everything of `KeyboardSkill` but its class attributes and `__init__`."""

    def setup(self, ctx: SkillContext) -> bool:
        self._ctx = ctx
        if self.adapter is None:
            self.adapter = make_adapter()
        if isinstance(self.adapter, UnavailableAdapter):
            log.info("Typing and key presses are unavailable here (%s); the tools will say so", self.adapter.why)
        return True

    def tools(self) -> list[Tool]:
        if self.adapter is None:
            self.adapter = make_adapter()
        return [TypeTextTool(self.adapter, self.wait, handover=self._handover),
                PressKeysTool(self.adapter, self.wait, handover=self._handover)]

    def _handover(self):
        """The hand-over for this turn (#2134): built when the input goes, as the assistant exists only then."""
        ctx = getattr(self, "_ctx", None)
        return handover_for(ctx.assistant) if ctx is not None and ctx.assistant is not None else None

    def match(self, text: str):
        """(tool name, its arguments, what was said) for 'type: ...' and 'press ...'; else None."""
        t = text.strip()
        m = _PRESS_CMD.fullmatch(t)
        if m and parse_combo(m.group(1)):
            return "press_keys", {"keys": m.group(1)}, t
        m = _TYPE.fullmatch(t)
        if m is None:
            return None
        sep, body = m.groups()
        if not re.search(r"[:,]", sep) and re.match(r"(?:of|is|are)\b", body, re.I):
            return None  # "type of weather" with no colon is a question
        return "type_text", {"text": body}, t

    async def run(self, ctx: SkillContext, request) -> str:
        name, args, said = request
        brain = getattr(ctx.assistant, "brain", None)
        if brain is None:
            return CANT
        text, ok = await brain.call_tool(name, args, said, speaker=ctx.speaker)  # the same gate as a call from Claude
        if ok:
            return DONE
        if text.startswith("Error: not allowed"):  # the gate said no
            return brain.voice_lock_refusal() or NO_YES
        if text.startswith("Error: tools are paused"):
            return "Tools are paused."
        return "That didn't work." if text.startswith("Error:") else text
