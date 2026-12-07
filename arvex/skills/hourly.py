"""Announce the hour out loud, like a butler's clock, turned on and off by voice (#794).

"Announce the hour", "tell me the time every hour" and "hourly chime on" turn it on; "stop announcing the
hour" and "hourly chime off" turn it off; "are you announcing the hour?" asks. None of these ask Claude.
While it is on, a small timer says "It's three o'clock, sir." at each full hour on the PC's speaker only.

The hour is skipped, never held for later, when Dilshan isn't at the PC (the notifier's presence window),
in `ARVEX_QUIET_HOURS`, or when ARVEX isn't idle: asleep, taking notes, listening, thinking or speaking.
That is why it doesn't use `Notifier.notify()`, which holds alerts through quiet hours and sends them to
the phone when he is away. The setting is saved in `hourly.json` next to `arvex.db`; off by default.

The commands and spoken lines live in `hourly_words.py` and the saved setting in `hourly_setting.py` (#1752);
they are imported back here, so `from arvex.skills.hourly import X` still works.
"""

from __future__ import annotations

import asyncio
import logging
from collections.abc import Awaitable, Callable
from datetime import datetime, time
from pathlib import Path

from ..hub import IDLE
from ..notify.policy import in_quiet_hours, parse_quiet_hours
from ..notify.presence import Presence
from . import Skill, SkillContext
from .hourly_setting import HourlySetting
from .hourly_words import (  # noqa: F401
    _CHIME,
    _HOUR,
    _HOURS,
    _LEADING,
    _OFF,
    _ON,
    _STATUS,
    _TRAILING,
    SAID_OFF,
    SAID_ON,
    SAID_STATUS_OFF,
    SAID_STATUS_ON,
    _plain,
    hour_line,
    hourly_command,
)

log = logging.getLogger(__name__)

SAVED_FILE = "hourly.json"  # in the data folder next to arvex.db

CHECK_SECONDS = 30.0  # the timer never sleeps longer than this, so a clock change or a PC sleep is caught up
WAKE_MARGIN = 0.5  # seconds past the hour the timer aims for, so it never wakes at 59:59.9
SAY_TIMEOUT = 90.0  # the whole spoken line, including waiting for a turn that has just started to end


class HourlySkill(Skill):
    name = "hourly"

    def __init__(self, setting: HourlySetting | None = None,
                 now: Callable[[], datetime] = datetime.now,
                 sleep: Callable[[float], Awaitable[None]] = asyncio.sleep,
                 present: Callable[[], bool] | None = None) -> None:
        self.setting = setting
        self._now = now
        self._sleep = sleep
        self._present = present  # None: Dilshan's presence the way the notifier reads it, built once ARVEX runs
        self._quiet: tuple[time, time] | None = None
        self._window = 300.0
        self._last_hour: tuple[int, int, int, int] | None = None  # (year, month, day, hour) last handled
        self._ctx = SkillContext()
        self._task: asyncio.Task | None = None

    def setup(self, ctx: SkillContext) -> bool:
        self._ctx = ctx
        settings = ctx.settings
        self._quiet = parse_quiet_hours(getattr(settings, "quiet_hours", "") or "")
        self._window = float(getattr(settings, "presence_minutes", 5.0)) * 60.0
        if self.setting is None:
            db_path = getattr(settings, "db_path", None)
            self.setting = HourlySetting(Path(db_path).parent / SAVED_FILE if db_path else None)
        if self.setting.on:
            self._ensure_timer()
        self._tell_self_state()
        return True

    async def close(self) -> None:
        task, self._task = self._task, None
        while task is not None and not task.done():  # see pc_health.close (#946)
            task.cancel()
            await asyncio.wait({task}, timeout=0.1)

    def match(self, text: str) -> str | None:
        return hourly_command(text)

    async def run(self, ctx: SkillContext, request: str) -> str:
        assert self.setting is not None
        if request == "status":
            return SAID_STATUS_ON if self.setting.on else SAID_STATUS_OFF
        on = request == "on"
        log.info("Hourly time %s", "on" if on else "off")
        if on != self.setting.on:
            self.setting.on = on
            await asyncio.to_thread(self.setting.save)
        self._tell_self_state()
        if on:
            self._last_hour = self._hour_key(self._now())  # turned on at 15:00:20: the next line is at 16:00
            self._ensure_timer()
        else:
            task, self._task = self._task, None
            if task is not None:
                task.cancel()  # left to unwind on its own: turning it on again makes a new task
        return SAID_ON if on else SAID_OFF

    # -- the timer

    def _ensure_timer(self) -> None:
        if self._task is not None and not self._task.done():
            return
        try:
            loop = asyncio.get_running_loop()
        except RuntimeError:
            return  # no loop yet (a test calling tick() itself)
        self._task = loop.create_task(self._loop(), name="arvex-hourly")
        self._task.add_done_callback(_log_failure)

    async def _loop(self) -> None:
        while self.setting is not None and self.setting.on:
            try:
                await self.tick()
            except Exception as exc:  # noqa: BLE001 - one bad hour never stops the timer
                log.warning("The hourly time failed (%s)", type(exc).__name__)
            now = self._now()
            until = 3600.0 - (now.minute * 60 + now.second + now.microsecond / 1e6)
            await self._sleep(min(until + WAKE_MARGIN, CHECK_SECONDS))

    @staticmethod
    def _hour_key(now: datetime) -> tuple[int, int, int, int]:
        return now.year, now.month, now.day, now.hour

    async def tick(self) -> str | None:
        """In the first minute of an hour not yet handled, say the time if nothing stops it.

        The hour counts as handled on the first look, spoken or skipped, so it is never said twice
        or held for later. Returns the line spoken, or None.
        """
        if self.setting is None or not self.setting.on:
            return None
        now = self._now()
        key = self._hour_key(now)
        if now.minute != 0 or key == self._last_hour:
            return None
        self._last_hour = key
        why = self._skip_reason(now)
        if why is not None:
            log.info("Hourly time skipped (%s)", why)
            return None
        assistant = self._ctx.assistant
        line = hour_line(now)
        try:
            spoken = await asyncio.wait_for(assistant.say(line), SAY_TIMEOUT)
        except asyncio.TimeoutError:
            spoken = False
        if not spoken:
            log.info("Hourly time not spoken (no face, or ARVEX stayed busy)")
            return None
        return line

    def _skip_reason(self, now: datetime) -> str | None:
        """Why this hour isn't said, or None to say it. Only ever the PC's own speaker."""
        hub, assistant = self._ctx.hub, self._ctx.assistant
        if hub is None or assistant is None:
            return "not running"
        if hub.notes_active:
            return "notes"
        if hub.state != IDLE:
            return hub.state  # sleeping, listening, thinking or speaking
        if in_quiet_hours(now.time(), self._quiet):
            return "quiet hours"
        if not self._at_pc(assistant):
            return "away"
        return None

    def _at_pc(self, assistant) -> bool:
        if self._present is None:
            presence = Presence(assistant.seconds_since_heard)
            window = self._window
            self._present = lambda: presence.at_pc(window)
        return self._present()

    def _tell_self_state(self) -> None:
        state = getattr(self._ctx.assistant, "self_state", None)
        if state is not None and self.setting is not None:
            state.features["announcing the hour"] = self.setting.on


def _log_failure(task: asyncio.Task) -> None:
    if not task.cancelled() and task.exception() is not None:
        log.error("The hourly time stopped: %s", type(task.exception()).__name__)
