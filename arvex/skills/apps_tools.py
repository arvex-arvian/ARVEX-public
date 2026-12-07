"""The open_app and close_app tools Claude may call, for the apps skill.

Moved out of `apps.py` (#1750), which re-exports the public names. The voice command (`apps_voice.py`) builds the same
tools for its gate, so a switched-off tool stays off on both paths.
"""

from __future__ import annotations

from typing import TYPE_CHECKING

from ..tools import Tier, Tool, ToolContext, ToolResult

if TYPE_CHECKING:
    from .apps import Apps

NOT_FOUND = "I can't find that app."

_NAME_SCHEMA = {"type": "object", "properties": {"name": {"type": "string", "description": "The app's name"}},
                "required": ["name"]}


class OpenAppTool(Tool):
    name = "open_app"
    description = ("Open an app installed on this PC by name, for example 'Chrome' or 'Spotify'. "
                   "Only apps installed on this PC; never files, websites or commands.")
    input_schema = _NAME_SCHEMA
    tier = Tier.SAFE
    timeout = 15.0
    untrusted = False

    def __init__(self, apps: Apps) -> None:
        self.apps = apps

    async def run(self, args: dict, ctx: ToolContext) -> ToolResult:
        match = await self.apps.locate(str(args.get("name", "")))
        if match.kind == "none":
            return ToolResult(NOT_FOUND, ok=False)
        if match.kind == "tie":
            return ToolResult(f"Two apps fit. Ask Dilshan: {self.apps.ask_which(match)}", ok=False)
        text = await self.apps.open(match.apps[0])
        opened = not text.startswith("I couldn't")  # "opened but isn't in front" still opened the app
        ctx.log.info("Tool open_app: %s", "ok" if opened else "failed")
        return ToolResult(text, ok=opened)


class CloseAppTool(Tool):
    name = "close_app"
    description = ("Ask an app installed on this PC to quit, for example 'Spotify'. It may ask to save first and "
                   "is never force-closed. Only apps installed on this PC; never files, websites or commands.")
    input_schema = _NAME_SCHEMA
    tier = Tier.CONFIRM
    timeout = 20.0
    untrusted = False

    def __init__(self, apps: Apps) -> None:
        self.apps = apps

    async def run(self, args: dict, ctx: ToolContext) -> ToolResult:
        match = await self.apps.locate(str(args.get("name", "")))
        if match.kind == "none":
            return ToolResult(NOT_FOUND, ok=False)
        if match.kind == "tie":
            return ToolResult(f"Two apps fit. Ask Dilshan: {self.apps.ask_which(match)}", ok=False)
        text = await self.apps.close(match.apps[0], ctx.cancelled)
        ctx.log.info("Tool close_app: %s", "closed" if text.startswith("Closed") else "not closed")
        return ToolResult(text, ok=text.startswith("Closed"))
