"""What the autopilot skill reports: the platforms' counts and today's runs (#1745: moved out of autopilot.py)."""

from __future__ import annotations

import asyncio
import logging
from datetime import datetime

from ..autopilot import platforms
from ..autopilot.jobs import PLATFORM_SCHEDULE
from ..autopilot.routine import NOT_BUILT_LINE
from ..autopilot.summary import summary_for
from .autopilot_spoken import spoken_clock

log = logging.getLogger("arvex.skills.autopilot")  # the old logger name, so log records read as before #1745


class AutopilotReportsMixin:
    """answer_platforms and day of AutopilotSkill (#1745)."""

    async def answer_platforms(self, request: str) -> str:
        """The round-3 platforms (#1090): today's counts from `platforms.json` (no mail call, no Claude), or
        switch one platform off or on. Counts only: never a buyer's name, an amount or a quote."""
        kind, _, key = request.partition(":")
        if kind == "off_all":
            return "Name one, for example 'stop checking Legiit'. Or say 'skip the platform check today'."
        if not self.platform_list:
            return "Platform checks are switched off in your settings."
        store, name = self.platform_store, platforms.PLATFORMS[key][2] if key else ""
        try:
            if kind in ("off", "on"):
                if key not in self.platform_list:
                    if kind == "off":
                        return f"{name} is switched off in your settings."
                    return f"{name} is switched off in your settings, so I can't turn it on by voice."
                changed = await asyncio.to_thread(store.set_off, key, kind == "off")
                if kind == "off":
                    return f"Done. I'll leave {name} out of the daily check." if changed else (
                        f"{name} is already off the check.")
                return f"Done. {name} is back in the daily check." if changed else f"I'm already checking {name}."
            if key and key not in self.platform_list:
                return f"{name} is switched off in your settings."
            today = self.clock().date()
            off = await asyncio.to_thread(store.off)
            if key and key in off:
                return f"I'm not checking {name}. Say 'start checking {name}' to turn it back on."
            state = self.routine.state.get("platform_check")
            last = (state.last_result if state is not None else None) or ""
            if last.startswith(NOT_BUILT_LINE) and "mail" in last:
                return "I can't check the platforms yet. The Earning mailbox isn't connected."
            if not await asyncio.to_thread(store.ran_today, today):
                at = spoken_clock(datetime.combine(today, PLATFORM_SCHEDULE.at))
                return f"The platform check hasn't run yet today. It runs at {at}, or say 'check my platforms'."
            counts = await asyncio.to_thread(store.today, today)
        except OSError as exc:
            log.warning("The platform check file could not be used (%s)", type(exc).__name__)
            return "I couldn't read or save the platform check, so nothing changed."
        shown = {k: c for k, c in counts.items() if k in self.platform_list and k not in off}
        return platforms.spoken(shown, key or None)

    async def day(self) -> str:
        """"What did the autopilot do today?": today's runs from the log, in one line (#980)."""
        try:
            return await asyncio.to_thread(summary_for, self.routine.log_path, self.clock().date())
        except OSError as exc:
            log.warning("The autopilot log could not be read (%s)", type(exc).__name__)
            return "I couldn't read the autopilot's log."
