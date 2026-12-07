"""The PC skill's volume, media key, brightness and lock tools, and the base they share (#1748)."""

from __future__ import annotations

import asyncio

from ..tools import Tool, ToolContext, ToolResult
from ._pc_adapter import PcAdapter, PcUnavailable
from ._pc_numbers import _new_level, say_number
from ._pc_text import CANT, NO_BRIGHTNESS, NO_SPEAKER


class _PcTool(Tool):
    untrusted = False  # local only, reads no outside text
    timeout = 5.0

    def __init__(self, adapter: PcAdapter) -> None:
        self.adapter = adapter

    async def run(self, args: dict, ctx: ToolContext) -> ToolResult:
        try:
            return await self.act(args, ctx)
        except PcUnavailable as e:
            return ToolResult(NO_SPEAKER if str(e) == NO_SPEAKER else CANT, ok=False)

    async def act(self, args: dict, ctx: ToolContext) -> ToolResult:
        raise NotImplementedError


class VolumeTool(_PcTool):
    name = "pc_volume"
    description = ("Change the PC's speaker volume. up and down move 10 points unless percent gives the step; "
                   "set goes to percent (0 to 100); mute and unmute switch the sound off and on.")
    input_schema = {"type": "object",
                    "properties": {"action": {"type": "string", "enum": ["up", "down", "set", "mute", "unmute"]},
                                   "percent": {"type": "integer"}},
                    "required": ["action"]}

    async def act(self, args: dict, ctx: ToolContext) -> ToolResult:
        action = str(args.get("action", "")).lower()
        if action not in ("up", "down", "set", "mute", "unmute"):
            return ToolResult("Say up, down, set, mute or unmute.", ok=False)
        if action in ("mute", "unmute"):
            if ctx.cancelled.is_set():
                return ToolResult("Cancelled.", ok=False)
            await asyncio.to_thread(self.adapter.set_mute, action == "mute")
            return ToolResult("Muted." if action == "mute" else "Unmuted.")
        level, muted = await asyncio.to_thread(self.adapter.volume)
        new = _new_level(args, level)
        if new is None:
            return ToolResult("What level should the volume be?", ok=False)
        if ctx.cancelled.is_set():
            return ToolResult("Cancelled.", ok=False)
        await asyncio.to_thread(self._apply, new, muted and action != "down")
        word = {"up": "Up to", "down": "Down to", "set": "Volume"}[action]
        return ToolResult(f"{word} {say_number(new)} percent.")

    def _apply(self, level: int, unmute: bool) -> None:
        if unmute:  # unmuting comes before raising
            self.adapter.set_mute(False)
        self.adapter.set_volume(level)


class MediaTool(_PcTool):
    name = "pc_media"
    description = "Send a media key to whatever is playing on the PC: play_pause, next or previous."
    input_schema = {"type": "object",
                    "properties": {"action": {"type": "string", "enum": ["play_pause", "next", "previous"]}},
                    "required": ["action"]}
    _SAID = {"play_pause": "Paused.", "next": "Next track.", "previous": "Previous track."}

    async def act(self, args: dict, ctx: ToolContext) -> ToolResult:
        action = str(args.get("action", "")).lower()
        if action not in self._SAID:
            return ToolResult("Say play or pause, next or previous.", ok=False)
        if ctx.cancelled.is_set():
            return ToolResult("Cancelled.", ok=False)
        await asyncio.to_thread(self.adapter.media_key, action)
        return ToolResult(self._SAID[action])  # the keys can't say what was playing


class BrightnessTool(_PcTool):
    name = "pc_brightness"
    description = ("Change the brightness of a laptop screen. up and down move 10 points unless percent gives "
                   "the step; set goes to percent (0 to 100). External monitors may not support it.")
    input_schema = {"type": "object",
                    "properties": {"action": {"type": "string", "enum": ["up", "down", "set"]},
                                   "percent": {"type": "integer"}},
                    "required": ["action"]}

    async def act(self, args: dict, ctx: ToolContext) -> ToolResult:
        action = str(args.get("action", "")).lower()
        if action not in ("up", "down", "set"):
            return ToolResult("Say up, down or set.", ok=False)
        current = await asyncio.to_thread(self.adapter.brightness)
        if current is None:
            return ToolResult(NO_BRIGHTNESS, ok=False)
        new = _new_level(args, current)
        if new is None:
            return ToolResult("What brightness should I set?", ok=False)
        if ctx.cancelled.is_set():
            return ToolResult("Cancelled.", ok=False)
        if not await asyncio.to_thread(self.adapter.set_brightness, new):
            return ToolResult(NO_BRIGHTNESS, ok=False)
        return ToolResult(f"Brightness {say_number(new)} percent.")


class LockTool(_PcTool):
    name = "pc_lock"
    description = "Lock the PC's screen at once. Nothing is closed or lost."

    async def act(self, args: dict, ctx: ToolContext) -> ToolResult:
        if ctx.cancelled.is_set():
            return ToolResult("Cancelled.", ok=False)
        await asyncio.to_thread(self.adapter.lock)
        return ToolResult("Locking.")
