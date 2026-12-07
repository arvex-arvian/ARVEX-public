"""The windows skill's `arrange_windows` tool and the gate both paths go through (split out of windows.py, #1746)."""

from __future__ import annotations

import asyncio
import time
from typing import TYPE_CHECKING

from ..apps import App
from ..tools import Tier, Tool, ToolContext, ToolResult
from ..tools.policy import Verdict
from ..winman import target_front
from . import SkillContext
from . import apps as apps_skill
from ._windows_text import (
    _SCREEN_ARG,
    ACTIONS,
    ASK_WINDOW,
    NO_GATE,
    NOTHING_IN_FRONT,
    PAUSED,
    SWITCHED_OFF,
    _moved_nothing,
    _screen_arg,
    pick_window,
)
from .pc import CANT

if TYPE_CHECKING:
    from .windows import WindowsSkill


class ArrangeWindowsTool(Tool):
    name = "arrange_windows"
    description = (
        "Arrange windows on the PC: focus (switch to an app), minimise, maximise, restore, left or right (fill that "
        "half of its screen), clear_desktop (minimise everything except ARVEX), restore_desktop (bring those "
        "back), to_screen (move it to monitor `screen`: a number like Windows Settings shows, \"next\", the "
        "screen's nickname such as \"laptop\", or its place such as \"left\" or \"top middle\") or where "
        "(which monitor the app is on; needs app). app is the app's name; leave it out to act on the window "
        "the user was using. Never closes, opens or types anything. If the app isn't open, say so and offer "
        "open_app.")
    input_schema = {"type": "object", "properties": {
        "action": {"type": "string", "enum": list(ACTIONS)},
        "app": {"type": "string", "description": "the app's name, as the user said it"},
        "screen": {"type": "string", "description": "to_screen only: the monitor number (1 to 9), \"next\", "
                                                   "a screen nickname or a place (left, right, top, top middle ...)"}},
        "required": ["action"]}
    tier = Tier.SAFE
    untrusted = False  # fixed lines and app names from the app list, never window titles
    timeout = 10.0

    def __init__(self, skill: WindowsSkill) -> None:
        self.skill = skill

    async def run(self, args: dict, ctx: ToolContext) -> ToolResult:
        action = str(args.get("action") or "")
        if action not in ACTIONS:
            return ToolResult("Pick one of: " + ", ".join(ACTIONS) + ".", ok=False)
        if ctx.cancelled.is_set():
            return ToolResult("Stopped.", ok=False)
        app = str(args.get("app") or "").strip() or None
        if action == "to_screen":
            word = " ".join(str(args.get("screen") or "").lower().split())
            if not _SCREEN_ARG.fullmatch(word):  # never echoed: tool input must not put its own text into the voice
                return ToolResult("Say which screen: a number, next, a nickname or a place like left.", ok=False)
            action = f"screen:{_screen_arg(word)}"
        if action == "where" and app is None:
            return ToolResult("Say which app.", ok=False)
        said = await self.skill.do(action, app, offer=False)
        return ToolResult(said, ok=not (action.startswith("screen:") and _moved_nothing(said)))


class _WindowsActions:
    """WindowsSkill's do(), app lookup and gate (a mixin, so WindowsSkill itself stays in windows.py)."""

    async def do(self, action: str, target: str | App | None, offer: bool) -> str:
        """The action itself. `offer` asks "Want me to open it?" on the voice path."""
        desk = self.desk
        if desk is None or not desk.wm.available:
            return CANT
        if action == "clear_desktop":
            return await desk.clear()
        if action == "restore_desktop":
            return await desk.bring_back()
        windows = await asyncio.to_thread(desk.wm.windows)
        if target is None:
            window = target_front(windows)
            if window is None:
                return NOTHING_IN_FRONT
            if action.startswith("screen:"):
                return await desk.to_screen(window, None, _screen_arg(action[7:]))
            return await desk.act(action, window, None)
        app = target if isinstance(target, App) else await self._locate(action, target, offer)
        if isinstance(app, str):
            return app
        if action == "where":
            return await desk.where(windows, app)
        window = pick_window(windows, app)
        if window is None:
            if offer:
                self._pending = ("open", app, time.monotonic() + ASK_WINDOW)
                return f"{app.name} isn't open. Want me to open it?"
            return f"{app.name} isn't open."
        if action.startswith("screen:"):
            return await desk.to_screen(window, app.name, _screen_arg(action[7:]))
        return await desk.act(action, window, app.name)

    async def _locate(self, action: str, spoken: str, offer: bool) -> App | str:
        apps = self.desk.apps if self.desk else None
        if apps is None:
            return apps_skill.NOT_FOUND
        match = await apps.locate(spoken)
        if match.kind == "none":
            return apps_skill.NOT_FOUND
        if match.kind == "tie":
            if offer:
                self._pending = (action, match.apps, time.monotonic() + ASK_WINDOW)
            return apps.ask_which(match)
        return match.apps[0]

    async def _gate(self, ctx: SkillContext, action: str, target) -> str | None:
        """The same gate as the tool path: pause, switched off or blocked."""
        return (await self._check(getattr(ctx.assistant, "brain", None), action, target))[0]

    async def _check(self, brain, action: str, target,
                     source: str = "voice") -> tuple[str | None, Verdict | None, dict]:
        """The refusal to say (None if allowed), the verdict and the args, so an allowed move can be logged."""
        policy = getattr(brain, "policy", None)
        if policy is None:
            return NO_GATE, None, {}
        pause = getattr(brain, "pause", None)
        if pause is not None and pause.paused:
            return PAUSED, None, {}
        args = {"action": "focus" if action == "open" else action}
        if action.startswith("screen:"):
            args = {"action": "to_screen", "screen": action[7:]}
        if action == "throw":
            args = {"action": "to_screen", "screen": str(target)}
            target = None
        if isinstance(target, App):
            args["app"] = target.name
        elif target:
            args["app"] = str(target)
        verdict = await policy.check(ArrangeWindowsTool(self), args, brain.confirm, source=source)
        return (None if verdict.allowed else SWITCHED_OFF), verdict, args
