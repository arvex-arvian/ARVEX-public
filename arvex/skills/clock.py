"""Pin the clock on the face by voice, remembered across restarts (#697).

The clock sits in the top HUD, which fades a few seconds after the mouse or a key. "Pin the clock",
"show the clock" and "keep the clock on screen" keep it showing while the rest of the HUD still fades;
"hide the clock" and "clock off" put it back to fading. None of these ask Claude; K on the face does
the same, and Claude gets a `set_clock` tool for any other wording. The setting is saved in
`clock.json` next to `arvex.db`, and sent to each face when it connects.
"""

from __future__ import annotations

import json
import logging
import os
import re
from pathlib import Path

from ..tools import Tool, ToolResult
from . import Skill, SkillContext

log = logging.getLogger(__name__)

SAVED_FILE = "clock.json"  # in the data folder next to arvex.db
SAID_ON = "Clock on."
SAID_OFF = "Clock off."
SAID_ALREADY_ON = "It's already on."
SAID_ALREADY_OFF = "It's already off."

_MAX_WORDS = 8  # a longer sentence is a question for Claude, not a command
_QUESTION_STARTS = ("why", "what", "how", "when", "who", "which", "where", "is ", "are ", "does ", "did ", "do ")
_CLOCK = re.compile(r"\bclock\b")
_NOT_THE_FACE_CLOCK = re.compile(r"\b(alarm|wall|body|o ?clock|is|isnt|was|wrong|slow|fast|set|change)\b")
_NEGATED = re.compile(r"\b(dont|do not|never)\b")  # "don't show the clock" goes to Claude, not the opposite
_HIDE = re.compile(r"\b(hide|off|unpin|stop showing|remove|get rid of)\b")
_SHOW = re.compile(r"\b(show|pin|keep|on|bring|put)\b")
_LEADING = re.compile(r"^(?:(?:hey|ok|okay|arvex|arvix|arvis|please|can you|could you|will you|would you)\s+)+")


def _plain(text: str) -> str:
    t = " ".join(re.sub(r"[^\w\s]", " ", text.lower().replace("'", "")).split())
    return _LEADING.sub("", t)


def clock_command(text: str) -> bool | None:
    """True to pin the clock, False to let it fade with the HUD, None if `text` isn't a clock command."""
    t = _plain(text)
    if not t or len(t.split()) > _MAX_WORDS or t.startswith(_QUESTION_STARTS):
        return None
    if not _CLOCK.search(t) or _NOT_THE_FACE_CLOCK.search(t) or _NEGATED.search(t):
        return None
    if _HIDE.search(t):
        return False
    if _SHOW.search(t):
        return True
    return None


class ClockSetting:
    """Whether the face keeps its clock showing, saved to `saved_path` so it lasts across restarts."""

    def __init__(self, saved_path: Path | None = None, default: bool = False) -> None:
        self.saved_path = saved_path
        self.on = default
        if saved_path is not None and saved_path.is_file():
            try:
                data = json.loads(saved_path.read_text(encoding="utf-8"))
                if isinstance(data, dict) and isinstance(data.get("on"), bool):
                    self.on = data["on"]
            except (OSError, ValueError):
                log.warning("The saved clock setting in %s can't be read; ignoring it.", saved_path.name)

    def set(self, on: bool) -> bool:
        """Switch and save. False when it was already that way."""
        if on == self.on:
            return False
        self.on = on
        self._save()
        return True

    def _save(self) -> None:
        if self.saved_path is None:
            return
        tmp = self.saved_path.with_name(self.saved_path.name + ".tmp")
        try:
            self.saved_path.parent.mkdir(parents=True, exist_ok=True)
            tmp.write_text(json.dumps({"on": self.on}), encoding="utf-8")
            os.replace(tmp, self.saved_path)
        except OSError as exc:
            log.warning("Couldn't save the clock setting (%s); it lasts until ARVEX restarts.", exc)


class SetClockTool(Tool):
    name = "set_clock"
    description = ("Keep the clock on your face's screen showing, or let it fade with the rest of the "
                   "on-screen text again. Remembered after a restart.")
    input_schema = {"type": "object",
                    "properties": {"on": {"type": "boolean",
                                          "description": "true keeps the clock showing, false lets it fade"}},
                    "required": ["on"]}
    untrusted = False  # changes and reads only ARVEX itself

    def __init__(self, skill: ClockSkill) -> None:
        self.skill = skill

    async def run(self, args: dict, ctx) -> ToolResult:
        if ctx.cancelled.is_set():
            return ToolResult("Cancelled.", ok=False)
        return ToolResult(await self.skill.switch(bool(args.get("on", True))))


class ClockSkill(Skill):
    name = "clock"

    def __init__(self, setting: ClockSetting | None = None) -> None:
        self.setting = setting
        self.ctx: SkillContext | None = None

    def setup(self, ctx: SkillContext) -> bool:
        self.ctx = ctx
        if self.setting is None:
            db_path = getattr(ctx.settings, "db_path", None)
            self.setting = ClockSetting(Path(db_path).parent / SAVED_FILE if db_path else None)
        if ctx.hub is not None:
            ctx.hub.on_message(self._on_face_message)
        self._tell_self_state()
        return True

    def tools(self) -> list[Tool]:
        return [SetClockTool(self)]

    def match(self, text: str) -> bool | None:
        return clock_command(text)

    async def run(self, ctx: SkillContext, request: bool) -> str:
        self.ctx = ctx
        return await self.switch(request)

    async def switch(self, on: bool) -> str:
        """Pin or unpin the clock, and what ARVEX says about it."""
        log.info("Clock %s", "pinned" if on else "unpinned")
        changed = self.setting.set(on)
        await self._send()  # also when unchanged, so every open face agrees
        if changed:
            return SAID_ON if on else SAID_OFF
        return SAID_ALREADY_ON if on else SAID_ALREADY_OFF

    async def _on_face_message(self, message: dict) -> None:
        kind = message.get("type")
        if kind == "clock" and isinstance(message.get("on"), bool):  # K on the face
            self.setting.set(message["on"])
            await self._send()
        elif kind == "face_shown":  # a face has just connected (or changed design): tell it the setting
            await self._send()

    async def _send(self) -> None:
        self._tell_self_state()
        hub = self.ctx.hub if self.ctx is not None else None
        if hub is not None:
            await hub.broadcast({"type": "clock", "on": self.setting.on})

    def _tell_self_state(self) -> None:
        assistant = self.ctx.assistant if self.ctx is not None else None
        state = getattr(assistant, "self_state", None)
        if state is not None and self.setting is not None:
            state.features["clock pinned on the face"] = self.setting.on
