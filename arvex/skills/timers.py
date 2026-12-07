"""Timers and alarms (#92): "set a pasta timer for 8 minutes", "how long left?", "wake me at 7".

A stopwatch (#708) counts up: "start a stopwatch", "how long has it been?", "stop the stopwatch". There is
at most one. It is matched here with no Claude call and no tool, needs no background check and does not
count toward the 10 timers and alarms.

Claude turns the spoken length or time into the `set_timer` / `set_alarm` tools; every sentence ARVEX
says back is built here, so the numbers match the ring on the face. "How long left?" and "cancel the
timer" are matched directly and need no Claude call. A background task checks twice a second while
anything is running, and delivers through the notifier as URGENT, so quiet hours never hold a timer
or an alarm that was asked for.

The face gets `{"type": "timer", "items": [...]}` on every set, cancel and fire (and when a face
connects), never every second: it draws the ring from `ends_at`. Everything lives in memory and is
gone after a restart. Delivery is at most once: an item is removed before it is announced. Turn the
skill off with ARVEX_TIMERS=0.

The words, limits and items live in _timers_words.py, the matching and the tools in _timers_tools.py,
adding, asking, cancelling and the stopwatch in _timers_ops.py, and the checker in _timers_check.py (#1746).
All are re-exported here; TimerSkill stays here so the loader finds it.
"""

from __future__ import annotations

import asyncio
import logging
import math  # noqa: F401
import re  # noqa: F401
from collections.abc import Callable
from dataclasses import dataclass  # noqa: F401
from datetime import datetime, timedelta  # noqa: F401

from ..intent import Target
from ..notify.policy import Urgency  # noqa: F401
from ..tools import Tier, Tool, ToolContext, ToolResult  # noqa: F401
from . import Skill, SkillContext, env_bool, strip_fillers  # noqa: F401
from ._timers_check import _log_failure, _TimerChecker  # noqa: F401
from ._timers_ops import _TimerSkillParts
from ._timers_tools import (  # noqa: F401
    _CANCEL,
    _EXTRA,
    _LEFT,
    _STOPWATCH,
    Ask,
    CancelTimerTool,
    SetAlarmTool,
    SetTimerTool,
    TimersLeftTool,
    _clean_label,
    _clean_name,
    _plain,
    _TimerTool,
    parse_command,
)
from ._timers_words import (  # noqa: F401
    CHECK_SECONDS,
    KINDS,
    MAX_ITEMS,
    MAX_LABEL,
    MAX_SECONDS,
    MIN_SECONDS,
    NOTIFY_TIMEOUT,
    SAID_NO_ALARMS,
    SAID_NO_LENGTH,
    SAID_NO_STOPWATCH,
    SAID_NO_TIME,
    SAID_NO_TIMERS,
    SAID_NOT_FOUND,
    SAID_STOPWATCH_RUNNING,
    SAID_STOPWATCH_STARTED,
    SAID_TOO_LONG,
    SAID_TOO_MANY,
    SAID_TOO_SHORT,
    Item,
    Stopwatch,
    TimerError,
    _count,
    _day_word,
    _join,
    _join_or,
    _length_adjective,
    _matches,
    _name,
    _parse_clock,
    _timer_noun,
    done_line,
    spoken_clock,
    spoken_duration,
    timer_message,
)

log = logging.getLogger(__name__)


# ---------------------------------------------------------------- the skill


class TimerSkill(_TimerSkillParts, _TimerChecker, Skill):
    name = "timers"
    targets = (
        Target("set_timer", "Start a countdown timer. seconds is the whole length in seconds.",
               ("set a timer for {seconds}", "timer for {seconds}", "start a timer for {seconds}",
                "{seconds} timer", "set timer {seconds}", "count down {seconds}", "start a {seconds} timer",
                "time {seconds}", "put a timer on for {seconds}"),
               args={"type": "object", "properties": {"seconds": {"type": "integer", "minimum": MIN_SECONDS,
                                                                  "maximum": MAX_SECONDS}},
                     "required": ["seconds"]},
               tool="set_timer"),
    )

    def __init__(self, clock: Callable[[], datetime] = datetime.now, interval: float = CHECK_SECONDS) -> None:
        self._clock = clock
        self._interval = interval
        self._ctx: SkillContext = SkillContext()
        self.items: list[Item] = []
        self.stopwatch: Stopwatch | None = None
        self._next_id = 1
        self._task: asyncio.Task | None = None

    def setup(self, ctx: SkillContext) -> bool:
        self._ctx = ctx
        if not env_bool("ARVEX_TIMERS", True):
            return False
        if ctx.hub is not None:
            ctx.hub.on_message(self._on_face_message)
        return True

    def tools(self) -> list[Tool]:
        return [SetTimerTool(self), SetAlarmTool(self), TimersLeftTool(self), CancelTimerTool(self)]

    # -- the face

    async def _send(self) -> None:
        hub = self._ctx.hub
        if hub is None:
            return
        try:
            await hub.broadcast(timer_message(self.items, self.stopwatch))
        except Exception as exc:  # noqa: BLE001 - a face problem never stops a timer
            log.warning("The timer ring could not be updated (%s)", type(exc).__name__)

    async def _on_face_message(self, message: dict) -> None:
        if message.get("type") == "face_shown":  # a face has just connected: give it the current list
            await self._send()

    # -- "how long left?", "cancel the timer" and the stopwatch by voice, answered here with no call to Claude

    def match(self, text: str) -> Ask | None:
        lowered = text.lower()
        if not any(word in lowered for word in ("left", "remaining", "cancel", "delete", "clear", "stop", "off",
                                                "kill", "timing", "been")):
            return None
        return parse_command(text)

    async def run(self, ctx: SkillContext, request: Ask) -> str:
        if request.action == "left":
            return self.left(request.name)
        if request.action == "stopwatch_start":
            return (await self.start_stopwatch())[0]
        if request.action == "stopwatch_time":
            return self.stopwatch_time()
        if request.action == "stopwatch_stop":
            return (await self.stop_stopwatch())[0]
        return (await self.cancel(request.name, request.kind))[0]
