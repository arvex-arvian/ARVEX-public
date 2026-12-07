"""The autopilot skill's on/off and status answers, and a job run by hand (#1745: moved out of autopilot.py)."""

from __future__ import annotations

import asyncio
import logging

from .. import lifeline
from ..autopilot.routine import ALREADY_RUNNING, BUSY, NO_BUDGET, NOT_BUILT, NOT_READY, STARTED, UNKNOWN
from .autopilot_spoken import _capital, paused_line, results_line, spoken_when, unpaused_line

log = logging.getLogger("arvex.skills.autopilot")  # the old logger name, so log records read as before #1745


class AutopilotStatusMixin:
    """run_now, outcome_line, start, stop, is_on and doing of AutopilotSkill (#1745)."""

    # -- the answers

    async def run_now(self, key: str) -> str:
        """"Run the email check now": one run by hand, under the routine's rules, said in one line."""
        return self.outcome_line(key, await self.routine.run_now(key))

    def outcome_line(self, key: str, outcome: str) -> str:
        """What ARVEX says about `routine.run_now(key)`'s outcome (also for the character videos, #933)."""
        routine = self.routine
        job = routine.job(key)
        name = job.spoken if job is not None else "that job"
        if outcome == STARTED:
            doing = "Making a Short" if key == "short" else f"Running {name}"
            return f"{doing} now. I'll tell you when it's done."
        if outcome == ALREADY_RUNNING:
            return f"{_capital(name)} is already running."
        if outcome == BUSY:
            running = routine.running()
            other = running.spoken if running is not None else "another autopilot job"
            return f"I can't yet, {other} is running. One autopilot job at a time."
        if outcome == NO_BUDGET:
            return "The budget says no more autopilot work for now."
        if outcome == NOT_BUILT:
            return f"{_capital(name)} isn't built yet."
        if outcome in (NOT_READY, UNKNOWN):
            return "I can't start jobs right now."
        return f"I can't while {outcome}."  # a hold reason: "tools are paused", "meeting notes run"

    async def start(self) -> str:
        routine = self.routine
        cleared = routine.unpause()
        if cleared:
            await routine.save()
        if routine.on:
            return "The autopilot's already on." + unpaused_line(cleared)
        routine.on = True
        log.info("Autopilot turned on by voice.")
        await asyncio.to_thread(lifeline.mark_autopilot_off, False)
        self.awake.hold()
        self._ensure_checker()
        first = routine.next_up()
        if first is None:
            return "Autopilot's on, but it has no jobs yet." + unpaused_line(cleared)
        opening = "Autopilot's on." if self.from_env else "Autopilot's on until ARVEX restarts."
        job, at = first
        return f"{opening} First up, {job.spoken} {spoken_when(at, self.clock())}." + unpaused_line(cleared)

    def stop(self) -> str:
        routine = self.routine
        if not routine.on:
            return "The autopilot's already off."
        routine.on = False  # a running job finishes; the checker stops after its next pass
        log.info("Autopilot turned off by voice.")
        lifeline.mark_autopilot_off(True)  # the starter won't reopen ARVEX after a crash now (G#416); a tiny write
        self.awake.release()
        running = routine.running()
        if running is not None:
            return f"Autopilot's off. I'll let {running.spoken} finish, then nothing new starts."
        return "Autopilot's off."

    def is_on(self) -> str:
        routine = self.routine
        if not routine.on:
            return "No, it's off. Say start the autopilot to turn it on."
        reason = routine.hold_reason()
        if reason is not None:
            return f"It's on, but waiting while {reason}."
        nxt = routine.next_up()
        if nxt is None:
            return "Yes, it's on, but it has no jobs yet."
        return f"Yes, it's on. Next up, {nxt[0].spoken} {spoken_when(nxt[1], self.clock())}."

    def doing(self) -> str:
        routine = self.routine
        running = routine.running()
        if not routine.on:
            if running is not None:
                return f"The autopilot's off, but {running.spoken} is running now." + results_line(routine)
            return "The autopilot's off, so nothing's running." + results_line(routine)
        nxt = routine.next_up(skip=running)
        later = f" Next, {nxt[0].spoken} {spoken_when(nxt[1], self.clock())}." if nxt is not None else ""
        if running is not None:
            line = f"Running {running.spoken} now." + later
        elif (reason := routine.hold_reason()) is not None:
            line = f"Nothing right now, {reason}." + later
        else:
            line = "Nothing right now." + later
        return line + paused_line(routine.paused()) + results_line(routine)
