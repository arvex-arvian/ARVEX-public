"""Tools for ARVEX's own controls (face, voice, screens, console, sleep...), so any wording works (#572).

The fixed phrases in `commands.py` stay as the fast path. Anything they miss goes to Claude, which
picks one of these tools. Each tool calls the same Assistant code as the spoken command and returns
what happened, which Claude then says. All of them are local and change only ARVEX itself, so they
are SAFE and their output is trusted.
"""

from __future__ import annotations

from ..commands import FACE_NAMES
from ..opening import SOUNDS
from ..voices import PRESETS
from .base import Tool, ToolContext, ToolResult

NOT_READY = "My controls aren't ready yet. Try again in a moment."


class ControlLink:
    """Points the tools at the Assistant, which is built after the tool registry.

    The Assistant sets `target` to itself; until then each tool says it isn't ready.
    """

    def __init__(self) -> None:
        self.target = None


class _ControlTool(Tool):
    untrusted = False  # changes and reads only ARVEX itself
    # Opening the side screens starts browsers in a thread, which a timeout cannot stop, so the
    # limit is well past how long that takes: Claude is never told it failed while it still happens.
    timeout = 60.0

    def __init__(self, link: ControlLink) -> None:
        self.link = link

    async def run(self, args: dict, ctx: ToolContext) -> ToolResult:
        target = self.link.target
        if target is None:
            return ToolResult(NOT_READY, ok=False)
        if ctx.cancelled.is_set():
            return ToolResult("Cancelled.", ok=False)
        return ToolResult(await self.act(target, args))

    async def act(self, target, args: dict) -> str:
        raise NotImplementedError


def _choice(args: dict, key: str, allowed: tuple[str, ...], default: str) -> str:
    value = str(args.get(key, default)).strip().lower()
    return value if value in allowed else default


FACES = (*FACE_NAMES, "next")


class SetFaceTool(_ControlTool):
    name = "set_face"
    description = ("Change your own face, the figure on screen (also called your image, look, avatar, design, "
                   "skin or outer). contour is your normal face, lifelike is the realistic particle face, "
                   "hologram is the holographic one, jarvis is the wireframe HUD. next picks the next one. "
                   "Use it when the user wants a different figure; for colours use set_theme.")
    input_schema = {"type": "object",
                    "properties": {"face": {"type": "string", "enum": list(FACES)}},
                    "required": ["face"]}

    async def act(self, target, args: dict) -> str:
        return await target.control_face(_choice(args, "face", FACES, "next"))


VOICES = ("normal", "own", *(p.key for p in PRESETS), "next")


def _voice_help() -> str:
    deep = ", ".join(f"{p.key} ({p.name}, number {i})" for i, p in enumerate(PRESETS, 1))
    return (f"Change your speaking voice. normal is your usual British voice, own is the voice cloned from "
            f"the user's recording, next is the next deep voice. The deep voices on this PC are: {deep}. "
            "Heavy is the lowest, Clear and Duo are the clearest. Use it for any request to sound different, "
            "lower, deeper, clearer or to go back to normal.")


class SetVoiceTool(_ControlTool):
    name = "set_voice"
    description = _voice_help()
    input_schema = {"type": "object",
                    "properties": {"voice": {"type": "string", "enum": list(VOICES)}},
                    "required": ["voice"]}

    async def act(self, target, args: dict) -> str:
        return await target.control_voice(_choice(args, "voice", VOICES, "next"))


class SetScreensTool(_ControlTool):
    name = "set_screens"
    description = ("Choose whether you use all the user's screens (the black side screens light up) or just "
                   "the one screen with your face. single closes the other screens, all brings them back. off "
                   "closes every screen, your face too, while you keep listening; your name opens them again.")
    input_schema = {"type": "object",
                    "properties": {"mode": {"type": "string", "enum": ["all", "single", "off"]}},
                    "required": ["mode"]}

    async def act(self, target, args: dict) -> str:
        return await target.control_screens(_choice(args, "mode", ("all", "single", "off"), "single"))


class ConsoleTool(_ControlTool):
    name = "console"
    description = ("Open your console (the terminal or log window with your green text) full screen on its "
                   "screen, or hide it again.")
    input_schema = {"type": "object",
                    "properties": {"action": {"type": "string", "enum": ["open", "hide"]}},
                    "required": ["action"]}

    async def act(self, target, args: dict) -> str:
        return await target.control_console(_choice(args, "action", ("open", "hide"), "open"))


class SleepTool(_ControlTool):
    name = "sleep"
    description = ("Go to sleep: your face dims and you only wake for the wake word, the hotkey or typing. "
                   "Use it when the user wants you to rest, go away for now, leave them alone or stop "
                   "listening. You fall asleep once your reply is spoken. "
                   "This is you, never the PC.")

    async def act(self, target, args: dict) -> str:
        return await target.control_sleep()


class InterruptionsTool(_ControlTool):
    name = "interruptions"
    description = ("Turn interruptions (barge-in) on or off. On: the user can talk over you to cut you off. "
                   "Off: only Escape or the hotkey stops you, so you stop cutting yourself off or "
                   "being interrupted.")
    input_schema = {"type": "object",
                    "properties": {"on": {"type": "boolean"}},
                    "required": ["on"]}

    async def act(self, target, args: dict) -> str:
        return await target.control_interruptions(bool(args.get("on")))


MUSIC = ("next", "on", "off", *SOUNDS)


class OpeningMusicTool(_ControlTool):
    name = "opening_music"
    description = ("Your opening music, played when you start up: change it to the next one, turn it on or "
                   f"off, or pick one by name ({', '.join(SOUNDS)}). Not for playing other music.")
    input_schema = {"type": "object",
                    "properties": {"choice": {"type": "string", "enum": list(MUSIC)}},
                    "required": ["choice"]}

    async def act(self, target, args: dict) -> str:
        return await target.control_opening(_choice(args, "choice", MUSIC, "next"))


class MemoryPageTool(_ControlTool):
    name = "memory_page"
    description = "Open or close the page on your screen that lists what you remember about the user."
    input_schema = {"type": "object",
                    "properties": {"open": {"type": "boolean"}},
                    "required": ["open"]}

    async def act(self, target, args: dict) -> str:
        return await target.control_memory_page(bool(args.get("open")))


def control_tools(link: ControlLink) -> list[Tool]:
    """One of each control tool, all pointing at `link`."""
    return [cls(link) for cls in (SetFaceTool, SetVoiceTool, SetScreensTool, ConsoleTool, SleepTool,
                                  InterruptionsTool, OpeningMusicTool, MemoryPageTool)]
