"""The face's TV layout, big enough to read from the sofa, switched by voice for this session (#83).

`ARVEX_FACE_LAYOUT` (config.py) picks how the face starts: "desk", the normal size, or "tv". "TV mode",
"switch to TV layout", "desk layout", "normal layout" and "switch layout" change it live without asking
Claude; D on the face does the same, and Claude gets a `set_layout` tool for any other wording. The
change lasts until ARVEX restarts. Each face is told the layout when it connects; `?layout=` in a face's
URL beats the setting there, but not a switch Dilshan asked for (`switched` in the message).
"""

from __future__ import annotations

import logging
import re

from ..config import FACE_LAYOUTS
from ..tools import Tool, ToolResult
from . import Skill, SkillContext

log = logging.getLogger(__name__)

CHOICES = (*FACE_LAYOUTS, "toggle")
SAID_ON = {"tv": "TV layout on.", "desk": "Desk layout on."}
SAID_ALREADY = {"tv": "Already in TV layout.", "desk": "Already in desk layout."}
SAID_BAD_CHOICE = "That isn't a layout. It's desk, tv or toggle."

_LEADING = re.compile(r"^(?:(?:hey|ok|okay|arvex|arvix|arvis|please|can you|could you|will you|would you)\s+)+")
_SWITCH = r"(?:(?:switch|change|go|move|put|turn)(?: (?:it|the face|your face))?(?: back)? (?:to|into|on) (?:the )?)?"
_TAIL = r"(?: on| please| now)?"
_TV = re.compile(_SWITCH + r"(?:tv|big screen) (?:layout|mode)" + _TAIL)
_DESK = re.compile(_SWITCH + r"(?:desk (?:layout|mode)|normal layout)" + _TAIL)
_TOGGLE = re.compile(r"(?:switch|change|toggle|swap) (?:the |your )?layout" + _TAIL)


def _plain(text: str) -> str:
    t = " ".join(re.sub(r"[^\w\s]", " ", text.lower().replace("'", "")).split())
    t = re.sub(r"\bt v\b", "tv", t)  # "T.V."
    return _LEADING.sub("", t)


def layout_command(text: str) -> str | None:
    """"tv", "desk" or "toggle" for a spoken layout command, None for anything else (questions included)."""
    t = _plain(text)
    if _TV.fullmatch(t):
        return "tv"
    if _DESK.fullmatch(t):
        return "desk"
    if _TOGGLE.fullmatch(t):
        return "toggle"
    return None


class SetLayoutTool(Tool):
    name = "set_layout"
    description = ("Change how big your face's text is. tv makes everything large enough to read from the sofa, "
                   "desk is the normal size. toggle switches. Use it for TV mode, big text, sofa or normal size. "
                   "Lasts until you restart.")
    input_schema = {"type": "object",
                    "properties": {"layout": {"type": "string", "enum": list(CHOICES)}},
                    "required": ["layout"]}
    untrusted = False  # changes and reads only ARVEX itself

    def __init__(self, skill: FaceLayoutSkill) -> None:
        self.skill = skill

    async def run(self, args: dict, ctx) -> ToolResult:
        if ctx.cancelled.is_set():
            return ToolResult("Cancelled.", ok=False)
        choice = str(args.get("layout", "")).strip().lower()
        if choice not in CHOICES:
            return ToolResult(SAID_BAD_CHOICE, ok=False)
        return ToolResult(await self.skill.switch(choice))


class FaceLayoutSkill(Skill):
    name = "face_layout"

    def __init__(self) -> None:
        self.ctx: SkillContext | None = None
        self.default = "desk"
        self.layout = "desk"
        self.switched = False  # Dilshan chose the layout this session, so it also beats a face's ?layout=

    def setup(self, ctx: SkillContext) -> bool:
        self.ctx = ctx
        default = getattr(ctx.settings, "face_layout", "desk")
        self.default = self.layout = default if default in FACE_LAYOUTS else "desk"  # Settings refuses the rest
        if ctx.hub is not None:
            ctx.hub.on_message(self._on_face_message)
        self._tell_self_state()
        return True

    def on_turn(self) -> None:
        self._tell_self_state()  # the Assistant exists by now, so the line is there before Claude reads it

    def tools(self) -> list[Tool]:
        return [SetLayoutTool(self)]

    def match(self, text: str) -> str | None:
        return layout_command(text)

    async def run(self, ctx: SkillContext, request: str) -> str:
        self.ctx = ctx
        return await self.switch(request)

    async def switch(self, choice: str) -> str:
        """Show the "tv" or "desk" layout, or "toggle" it, and what ARVEX says about it."""
        target = choice if choice in FACE_LAYOUTS else ("desk" if self.layout == "tv" else "tv")
        changed = target != self.layout
        self.layout, self.switched = target, True
        log.info("Face layout %s", target)
        await self._send()  # also when unchanged, so every open face agrees
        return SAID_ON[target] if changed else SAID_ALREADY[target]

    async def _on_face_message(self, message: dict) -> None:
        kind = message.get("type")
        if kind == "layout" and message.get("layout") in FACE_LAYOUTS:  # D on the face
            self.layout, self.switched = message["layout"], True
            await self._send()  # the other open faces follow
        elif kind == "face_shown":  # a face has just connected (or changed design): tell it the layout
            await self._send()

    async def _send(self) -> None:
        self._tell_self_state()
        hub = self.ctx.hub if self.ctx is not None else None
        if hub is not None:
            await hub.broadcast({"type": "layout", "layout": self.layout, "switched": self.switched})

    def _tell_self_state(self) -> None:
        assistant = self.ctx.assistant if self.ctx is not None else None
        state = getattr(assistant, "self_state", None)
        if state is not None:
            state.layout, state.default_layout = self.layout, self.default
