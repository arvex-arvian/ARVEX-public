"""Timers (#92): matching what was said, and the tools Claude calls.

Split out of timers.py (#1746); timers.py re-exports every name here.
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from typing import TYPE_CHECKING

from ..tools import Tier, Tool, ToolContext, ToolResult
from . import strip_fillers
from ._timers_words import KINDS, MAX_LABEL

if TYPE_CHECKING:
    from .timers import TimerSkill

# ---------------------------------------------------------------- matching what was said

_EXTRA = ("can you", "could you", "will you", "would you", "for me", "now", "sir")
_LEFT = re.compile(
    r"(?:how (?:long|much time)(?: is| have i got| do i have| does it have| is there)? (?:left|remaining|to go)"
    r"|(?:how long|what) is left|time (?:left|remaining))"
    r"(?: (?:on|for|till|until) (?:the |my )?(?P<name>.+?)?(?: )?(?:timers?|alarm))?")
_CANCEL = re.compile(r"(?:cancel|delete|clear|stop|turn off|kill) (?:the |my )?"
                     r"(?:(?P<name>[a-z0-9 ]+?) )?(?P<kind>timer|alarm)")
_STOPWATCH = (  # whole sentences only: "stop" alone or "how long has it been since ..." are not for us
    ("stopwatch_start", re.compile(r"start (?:a |the |my )?stopwatch|start timing")),
    ("stopwatch_time", re.compile(r"how long has it been|(?:the )?stopwatch time|how long on the stopwatch")),
    ("stopwatch_stop", re.compile(r"stop (?:the |my )?stopwatch|stop timing")),
)


def _plain(text: str) -> str:
    return strip_fillers(text, _EXTRA)


def _clean_name(name: str | None) -> str:
    words = [w for w in (name or "").lower().split() if w not in ("the", "my", "a", "timer", "alarm")]
    return " ".join(words)[:MAX_LABEL]


def _clean_label(raw: object) -> str:
    if not isinstance(raw, str):
        return ""
    return _clean_name(re.sub(r"[^\w\s'-]", " ", raw))


@dataclass(frozen=True)
class Ask:
    action: str  # "left", "cancel", "stopwatch_start", "stopwatch_time" or "stopwatch_stop"
    name: str = ""
    kind: str = ""


def parse_command(text: str) -> Ask | None:
    plain = _plain(text)
    found = _LEFT.fullmatch(plain)
    if found:
        return Ask("left", _clean_name(found.group("name")))
    found = _CANCEL.fullmatch(plain)
    if found:
        return Ask("cancel", _clean_name(found.group("name")), found.group("kind"))
    for action, pattern in _STOPWATCH:
        if pattern.fullmatch(plain):
            return Ask(action)
    return None


# ---------------------------------------------------------------- the tools


class _TimerTool(Tool):
    tier = Tier.SAFE  # only touches ARVEX's own memory
    untrusted = False  # the results are our own sentences
    timeout = 15.0

    def __init__(self, skill: TimerSkill) -> None:
        self.skill = skill


class SetTimerTool(_TimerTool):
    name = "set_timer"
    description = (
        "Start a countdown timer ('set a timer for 10 minutes', 'a pasta timer for 8 minutes'). seconds is the "
        "whole length in seconds; label is its name if one was given ('pasta'), else leave it out. If no length was "
        "given, ask how long. For timers and alarms always use the timer tools and say their sentence as it is. "
        "Never work out the time left yourself."
    )
    input_schema = {"type": "object", "properties": {
        "seconds": {"type": "integer", "description": "Length in seconds: 10 minutes is 600."},
        "label": {"type": "string", "description": "A short name such as 'pasta'; omit if none."}},
        "required": ["seconds"]}

    async def run(self, args: dict, ctx: ToolContext) -> ToolResult:
        if ctx.cancelled.is_set():
            return ToolResult("Not set.", ok=False)
        said, ok = await self.skill.set_timer(args.get("seconds"), args.get("label"), guest=ctx.guest)
        return ToolResult(said, ok=ok)


class SetAlarmTool(_TimerTool):
    name = "set_alarm"
    description = (
        "Set a wake-up alarm ('wake me at 7', 'set an alarm for 6:30'). at is the LOCAL time of day as 24-hour "
        "HH:MM, e.g. 07:00 or 18:30. A bare hour with no a.m. or p.m. means the next one ahead. The alarm rings "
        "at the next such time, today or tomorrow. If no time was given, ask. Say the tool's sentence as it is."
    )
    input_schema = {"type": "object", "properties": {
        "at": {"type": "string", "description": "24-hour local time, HH:MM"},
        "label": {"type": "string", "description": "Optional short name."}},
        "required": ["at"]}

    async def run(self, args: dict, ctx: ToolContext) -> ToolResult:
        if ctx.cancelled.is_set():
            return ToolResult("Not set.", ok=False)
        said, ok = await self.skill.set_alarm(args.get("at"), args.get("label"))
        return ToolResult(said, ok=ok)


class TimersLeftTool(_TimerTool):
    name = "timers_left"
    description = (
        "How long is left on the running timers and alarms ('how long left?'). Say the tool's sentence as it is; "
        "never work out the time left yourself."
    )
    input_schema = {"type": "object", "properties": {"label": {"type": "string"}}}

    async def run(self, args: dict, ctx: ToolContext) -> ToolResult:
        return ToolResult(self.skill.left(_clean_label(args.get("label")), guest=ctx.guest))


class CancelTimerTool(_TimerTool):
    name = "cancel_timer"
    description = (
        "Cancel a running timer or alarm. With one running no label is needed. With two or more the tool asks which "
        "one; call it again with the label the owner gives. kind is 'timer' or 'alarm' if they said which. "
        "Say the tool's sentence as it is."
    )
    input_schema = {"type": "object", "properties": {
        "label": {"type": "string"}, "kind": {"type": "string", "enum": list(KINDS)}}}

    async def run(self, args: dict, ctx: ToolContext) -> ToolResult:
        if ctx.cancelled.is_set():
            return ToolResult("Not cancelled.", ok=False)
        kind = args.get("kind") if args.get("kind") in KINDS else ""
        said, ok = await self.skill.cancel(_clean_label(args.get("label")), kind, guest=ctx.guest)
        return ToolResult(said, ok=ok)
