"""Turn each brain source on or off by voice (#963): "ARVEX, stop using the API", "which brains are on?".

The switches live in `arvex.sources`. Short whole commands are answered here without asking Claude;
Claude also gets a `set_brain_source` tool for other wordings. ARVEX never switches off its last brain
for live chat, and says so instead.

"Use local first" / "stop using local first" (#47) switch local first (`arvex.router`) and keep it in .env; the
status reply says whether it is on. Only the user's own words change it.

The commands and spoken lines live in `brain_sources_words.py` and the status and Max-left lines in
`brain_sources_status.py` (#1752); they are imported back here, so `from arvex.skills.brain_sources import X`
still works.
"""

from __future__ import annotations

import asyncio
import logging

from .. import router, workbrain
from ..sources import SourceSwitches, switches
from ..text import clean_for_speech  # noqa: F401
from ..tools import Tool, ToolResult
from ..usage import API, FREE, MAX, SOURCES  # noqa: F401
from . import Skill, SkillContext
from .brain_sources_status import _has_local, left_line, status_line
from .brain_sources_words import (  # noqa: F401
    _FREE_BRAIN,
    _LEAD,
    _LEFT,
    _LF_OFF,
    _LF_ON,
    _MAX_WORDS,
    _NAME,
    _OFF,
    _ON,
    _STATUS,
    _TOOLS_OFF,
    _TOOLS_ON,
    LF_STATUS_OFF,
    LF_STATUS_ON,
    LF_STATUS_PAUSED,
    LOCAL_FIRST,
    LOCAL_TOOLS,
    NAMES,
    SAID_ALREADY,
    SAID_LAST_API,
    SAID_LAST_FREE,
    SAID_LF_FREE_OFF,
    SAID_LF_NO_KEY,
    SAID_LF_NO_LOCAL,
    SAID_LF_NOT_SAVED,
    SAID_LF_OFF,
    SAID_LF_OFF_NO_KEY,
    SAID_LF_ON,
    SAID_MAX_OFF,
    SAID_NO_KEY_STATUS,
    SAID_OFF,
    SAID_ON,
    SAID_TOOL_ON,
    SAID_TOOLS_ALREADY_OFF,
    SAID_TOOLS_ALREADY_ON,
    SAID_TOOLS_OFF,
    SAID_TOOLS_ON,
    _plain,
    _source_of,
    sources_command,
)
from .pc import say_number  # noqa: F401

log = logging.getLogger(__name__)


class SetBrainSourceTool(Tool):
    name = "set_brain_source"
    description = ("Turn one of your brain sources off: 'api' (the Claude API, used for live chat), "
                   "'max' (Claude Code on the user's Max plan, used for big work jobs) or 'free' (free models). "
                   "Only when the user asks. Turning one on needs the user's own words, not this tool.")
    input_schema = {"type": "object",
                    "properties": {"source": {"type": "string", "enum": list(SOURCES)},
                                   "on": {"type": "boolean"}},
                    "required": ["source", "on"]}
    untrusted = False  # changes and reads only ARVEX itself

    def __init__(self, skill: BrainSourcesSkill) -> None:
        self.skill = skill

    async def run(self, args: dict, ctx) -> ToolResult:
        if ctx.cancelled.is_set():
            return ToolResult("Cancelled.", ok=False)
        source = args.get("source")
        if source not in SOURCES:
            return ToolResult("Unknown source.", ok=False)
        if args.get("on", False) is not False:  # turning one on (Max above all) only by the user's own command
            return ToolResult(SAID_TOOL_ON, ok=False)
        return ToolResult(self.skill.switch(source, False))


class BrainSourcesSkill(Skill):
    name = "brain_sources"

    def __init__(self, sw: SourceSwitches | None = None) -> None:
        self.sw = sw

    def setup(self, ctx: SkillContext) -> bool:
        if self.sw is None:
            self.sw = switches()
        return True

    def tools(self) -> list[Tool]:
        return [SetBrainSourceTool(self)]

    def match(self, text: str):
        return sources_command(text)

    async def run(self, ctx: SkillContext, request) -> str:
        brain = getattr(getattr(ctx, "assistant", None), "brain", None)
        if request == "status":
            return status_line(self.sw, brain)
        if request == "left":
            return await left_line(workbrain.current())
        source, on = request
        if source == LOCAL_TOOLS:
            return self.switch_local_tools(on)
        if source == LOCAL_FIRST:
            return await self.local_first(brain, on)
        return self.switch(source, on)

    def switch_local_tools(self, on: bool) -> str:
        """Let the local brain use its safe tools (#50), or keep them with Claude, and say so."""
        if not self.sw.set_local_tools(on):
            return SAID_TOOLS_ALREADY_ON if on else SAID_TOOLS_ALREADY_OFF
        log.info("Local tools %s", "on" if on else "off")
        return SAID_TOOLS_ON if on else SAID_TOOLS_OFF

    async def local_first(self, brain, on: bool) -> str:
        """Turn local first on or off (#47), keep it in .env, and say what now applies. Only the user's own words
        reach this: Claude has no tool for it."""
        if on and not _has_local(brain):
            return SAID_LF_NO_LOCAL  # nothing saved, as `--check` warns about it
        if on and brain.client is None:
            return SAID_LF_NO_KEY
        if brain is not None and brain.local_first == on and router.enabled() == on:
            return SAID_ALREADY.format(name="Local first", state="on" if on else "off")
        if brain is not None:
            brain.set_local_first(on)
        try:
            await asyncio.to_thread(router.save, on)
            saved = ""
        except OSError as exc:
            log.warning("Couldn't save local first to .env (%s)", type(exc).__name__)
            saved = SAID_LF_NOT_SAVED
        log.info("Local first %s", "on" if on else "off")
        if not on:
            return (SAID_LF_OFF_NO_KEY if brain is not None and brain.client is None else SAID_LF_OFF) + saved
        return (SAID_LF_ON if self.sw.is_on(FREE) else SAID_LF_FREE_OFF) + saved

    def switch(self, source: str, on: bool) -> str:
        """Switch one source and say what happened."""
        if not on and self.sw.is_on(source) and not self.sw.can_turn_off(source):
            return SAID_LAST_API if source == API else SAID_LAST_FREE
        if not self.sw.set(source, on):
            name = NAMES[source]
            return SAID_ALREADY.format(name=name[0].upper() + name[1:], state="on" if on else "off")
        log.info("Brain source %s %s", source, "on" if on else "off")
        return SAID_ON[source] if on else SAID_OFF[source]
