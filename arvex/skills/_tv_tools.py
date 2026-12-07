"""What each TV tool says and does (split out of `tv.py`, #1746).

The tools themselves (`tv.TvPowerTool`, `tv.TvAppTool`, `tv.TvVolumeTool`) are these parts on top of
`tv._TvTool`, which stays in `tv.py` because its `run` reads `tv.CALL_TIMEOUT` at call time.
"""

from __future__ import annotations

import asyncio

from ..tools import ToolContext, ToolResult
from ._tv_base import APPS, ONLY_APPS, STEP, USE_REMOTE, WAKING
from .pc import _new_level, say_number


class _TvPowerPart:
    name = "tv_power"
    description = ("Turn the TV on or off, pause or play what it shows, or check whether it is on. Only for "
                   "the TV, never the PC. Off, pause and play need the Google TV Streamer (#1015); without it, "
                   "say to use the remote.")
    input_schema = {"type": "object",
                    "properties": {"action": {"type": "string", "enum": ["on", "off", "pause", "play", "status"]}},
                    "required": ["action"]}

    async def act(self, args: dict, ctx: ToolContext) -> ToolResult:
        action = str(args.get("action", "")).lower()
        if action in ("off", "pause", "play"):
            act = getattr(self.adapter, "power_off" if action == "off" else action, None)
            if act is None:  # the Hisense on its own: no open protocol for these
                return ToolResult(USE_REMOTE, ok=False)
            if ctx.cancelled.is_set():
                return ToolResult("Cancelled.", ok=False)
            await asyncio.to_thread(act)
            return ToolResult({"off": "Turning the TV off.", "pause": "Paused.", "play": "Playing."}[action])
        if action == "status":
            on = await asyncio.to_thread(self.adapter.is_on)
            return ToolResult("Yes, the TV is on." if on else "No, the TV is off.")
        if action != "on":
            return ToolResult("Say on, or ask if the TV is on.", ok=False)
        if ctx.cancelled.is_set():
            return ToolResult("Cancelled.", ok=False)
        await asyncio.to_thread(self.adapter.wake)
        return ToolResult(WAKING)


class _TvAppPart:
    name = "tv_app"
    description = "Open YouTube or Netflix on the TV. No other apps. Only when the user says the TV."
    input_schema = {"type": "object",
                    "properties": {"app": {"type": "string", "enum": ["youtube", "netflix"]}},
                    "required": ["app"]}

    async def act(self, args: dict, ctx: ToolContext) -> ToolResult:
        app = APPS.get(str(args.get("app", "")).strip().lower())
        if app is None:
            return ToolResult(ONLY_APPS, ok=False)
        if ctx.cancelled.is_set():
            return ToolResult("Cancelled.", ok=False)
        await asyncio.to_thread(self.adapter.launch, app)
        return ToolResult(f"Opening {app} on the TV.")


class _TvVolumePart:
    name = "tv_volume"
    description = ("Change the TV's volume, only when the user says the TV (for the PC use pc_volume). up and "
                   "down move 5 points unless percent gives the step; set goes to percent (0 to 100); mute and "
                   "unmute switch the TV's sound off and on.")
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
            return ToolResult("TV muted." if action == "mute" else "TV unmuted.")
        change = getattr(self.adapter, "change_volume", None)
        if change is not None:  # the Streamer (#1015): read and step over one connection, inside one time limit
            if ctx.cancelled.is_set():
                return ToolResult("Cancelled.", ok=False)
            new = await asyncio.to_thread(change, lambda level: _new_level(args, level, STEP))
            if new is None:
                return ToolResult("What level should the TV volume be?", ok=False)
            return ToolResult(f"TV volume {say_number(new)}.")
        level, _ = await asyncio.to_thread(self.adapter.volume)
        new = _new_level(args, level, STEP)
        if new is None:
            return ToolResult("What level should the TV volume be?", ok=False)
        if ctx.cancelled.is_set():
            return ToolResult("Cancelled.", ok=False)
        await asyncio.to_thread(self.adapter.set_volume, new)
        return ToolResult(f"TV volume {say_number(new)}.")
