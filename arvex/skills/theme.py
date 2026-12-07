"""Screen-look themes by voice (#1239): "blue and green theme", "next theme", "theme off", "list themes".

A theme recolours the face and HQ on this PC (later the light strips too) from one palette in `arvex/themes.py`. The
theme is sent to the face and HQ before ARVEX speaks, so the colours ease in while the line is said, and it is saved in
`theme.json` next to arvex.db and sent again to each face that connects (HQ gets it on connecting from
`arvex/levels_theme.py`). Key E on the face says "next theme". Claude gets a
`set_theme` tool for any other wording. The face design and the theme stay independent: neither changes the other.
"""

from __future__ import annotations

import asyncio
import logging
from pathlib import Path

from .. import themes
from ..levels_theme import ThemeWatchers
from ..tools import Tool, ToolResult
from . import Skill, SkillContext
from ._theme_setting import SAVED_FILE, ThemeSetting
from ._theme_words import ThemeRequest, plain, theme_command

log = logging.getLogger(__name__)

SAID_OFF = "Back to my normal colours."
SAID_ALREADY_OFF = "I'm already in my normal colours."
NOT_SAVED = ", but I couldn't save it, so it won't last past a restart."


def spoken_list() -> str:
    """ "I have blue and green, blue and purple, burgundy and gold, and white and rose." """
    names = [name.lower() for name in themes.names()]
    return f"I have {', '.join(names[:-1])}, and {names[-1]}." if len(names) > 1 else f"I have {names[0]}."


def said_on(theme: themes.Theme) -> str:
    return f"{theme.name} theme on."


def said_unknown(name: str) -> str:
    return f"I don't have {'a ' + name if name else 'that'} theme. {spoken_list()}"


class SetThemeTool(Tool):
    name = "set_theme"
    description = ("Change your screen colours (face and HQ on this PC) to a named theme, or off for your normal "
                   "colours. Not the face design (set_face) and not the room lights. Remembered after a restart.")
    input_schema = {"type": "object",
                    "properties": {"theme": {"type": "string", "enum": [t.key for t in themes.THEMES] + ["off"]}},
                    "required": ["theme"]}
    untrusted = False  # changes and reads only ARVEX itself

    def __init__(self, skill: ThemeSkill) -> None:
        self.skill = skill

    async def run(self, args: dict, ctx) -> ToolResult:
        if ctx.cancelled.is_set():
            return ToolResult("Cancelled.", ok=False)
        key = str(args.get("theme", "")).strip().lower()
        if key == "off":
            return ToolResult(await self.skill.apply(None))
        theme = themes.get(key)
        if theme is None:
            return ToolResult(said_unknown(""), ok=False)
        return ToolResult(await self.skill.apply(theme))


class ThemeSkill(Skill):
    name = "theme"
    order = 50  # before the lights (100): "theme off" is the screen colours, never the room lights

    def __init__(self, setting: ThemeSetting | None = None) -> None:
        self.setting = setting
        self.ctx: SkillContext | None = None
        self._saving = asyncio.Lock()  # one write at a time, so two quick changes can't share the temp file

    def setup(self, ctx: SkillContext) -> bool:
        self.ctx = ctx
        if self.setting is None:
            db_path = getattr(ctx.settings, "db_path", None)
            self.setting = ThemeSetting(Path(db_path).parent / SAVED_FILE if db_path else None)
        if ctx.hub is not None:
            ctx.hub.on_message(self._on_face_message)
        self._tell_self_state()
        try:  # skills are set up just before the Assistant exists: tell its HQ watchers the saved theme right after
            asyncio.get_running_loop().call_soon(self._seed)
        except RuntimeError:  # no loop (a test): the first change or face connecting tells them
            pass
        return True

    def tools(self) -> list[Tool]:
        return [SetThemeTool(self)]

    def match(self, text: str) -> ThemeRequest | None:
        return theme_command(text)

    async def run(self, ctx: SkillContext, request: ThemeRequest) -> str:
        self.ctx = ctx
        current = self.setting.theme
        if request.action == "list":
            return spoken_list()
        if request.action == "unknown":
            return said_unknown(request.said)
        if request.action == "off":
            return SAID_ALREADY_OFF if current is None else await self.apply(None)
        if request.action == "next":
            order = [None, *themes.THEMES]
            return await self.apply(order[(order.index(current) + 1) % len(order)])
        theme = themes.get(request.key)
        if theme is None:
            return said_unknown("")
        if theme == current:
            return f"Already on {plain(theme.name)}."
        return await self.apply(theme)

    async def apply(self, theme: themes.Theme | None) -> str:
        """Show `theme` (None: the normal colours) on every face, save it, and say so."""
        log.info("Theme: %s", theme.key if theme else "off")
        self.setting.theme = theme
        await self._send()  # first, so the colours change while the line is spoken
        async with self._saving:
            saved = await asyncio.to_thread(self.setting.save)
        said = said_on(theme) if theme else SAID_OFF
        return said if saved else said[:-1] + NOT_SAVED

    async def _on_face_message(self, message: dict) -> None:
        if message.get("type") == "face_shown":  # a face has just connected (or changed design): tell it the theme
            await self._send()

    async def _send(self) -> None:
        self._tell_self_state()
        message = themes.message(self.setting.theme)
        hub = self.ctx.hub if self.ctx is not None else None
        if hub is not None:
            await hub.broadcast(message)
        hq = self._hq()
        if hq is not None:  # HQ open on this PC, on any tab (/levels?only=theme)
            await hq.announce(message)

    def _hq(self) -> ThemeWatchers | None:
        """The assistant's HQ theme watchers (`arvex/levels_theme.py`), or None when there is no levels feed."""
        assistant = self.ctx.assistant if self.ctx is not None else None
        return getattr(getattr(assistant, "levels", None), "theme", None)

    def _seed(self) -> None:
        """An HQ page that connects before any change gets the saved theme, and Claude's selfstate line has it too."""
        hq = self._hq()
        if hq is not None and self.setting is not None:
            hq.last = themes.message(self.setting.theme)
        self._tell_self_state()

    def _tell_self_state(self) -> None:
        assistant = self.ctx.assistant if self.ctx is not None else None
        state = getattr(assistant, "self_state", None)
        if state is not None and self.setting is not None:
            state.theme = self.setting.theme.name if self.setting.theme else ""
