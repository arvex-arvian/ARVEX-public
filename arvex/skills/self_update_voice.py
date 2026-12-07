""""Are you up to date?" and "update yourself" for the self-update skill (#1304), and the hand-over.

Moved out of `self_update.py` (#1750), which re-exports every name. `UpdateByVoice` is the voice and hand-over
half of `SelfUpdateSkill`; the timer and the reads stay there.
"""

from __future__ import annotations

import asyncio
import contextlib
import logging
import os
import re
import signal
import subprocess
import sys
from collections.abc import Callable
from pathlib import Path

from .. import lifeline, update
from ..config import PROJECT_ROOT, env_before_file
from ..hub import SLEEPING
from ..tools import Tier
from . import Question, SkillContext, strip_fillers

log = logging.getLogger("arvex.skills.self_update")  # the same logger as before the split (#1750)

ASK_FETCH = 3.0  # a fetch for a spoken question is given this long, then the last value is used
HANDOFF_WAIT = 60.0  # after a spoken yes: how long to wait for the reply to end before giving up

SAID_UNKNOWN = "I can't tell right now."
SAID_UP_TO_DATE = "Up to date."
SAID_CONFIRMED = "Updating now. I'll be back in a moment."
SAID_NOT_NOW = "Alright, I'll leave it."
SAID_CANT_START = "I couldn't start the update. Nothing has changed."

_STATUS = re.compile(r"(?:are you|is it) up to date(?: yet)?|how far behind are you")
_UPDATE = re.compile(r"update yourself")

Exit = Callable[[], None]
Spawn = Callable[[int, str], None]


def _plain(text: str) -> str:
    return strip_fillers(text.replace("'", ""), ("now", "right now"))


def spawn_updater(pid: int, trigger: str, root: Path = PROJECT_ROOT) -> None:
    """Start the updater in a process of its own that outlives this one. The arguments are fixed words and a number.

    It gets the environment from before .env was read, so the ARVEX it starts again reads the current .env
    (config.load_env_file lets variables already set win), as the starter's launch does (#929).
    """
    flags = getattr(subprocess, "DETACHED_PROCESS", 0) | getattr(subprocess, "CREATE_NEW_PROCESS_GROUP", 0)
    subprocess.Popen([sys.executable, "-m", "arvex.updater", "--wait-pid", str(pid), "--trigger", trigger],
                     cwd=root, creationflags=flags, close_fds=True, env=env_before_file(), stdin=subprocess.DEVNULL,
                     stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, start_new_session=os.name != "nt")


def request_exit() -> None:
    """Close ARVEX the way Ctrl+C does, so every part shuts down in order."""
    signal.raise_signal(signal.SIGINT)


def behind_line(behind: int) -> str:
    return SAID_UP_TO_DATE if behind == 0 else f"{behind} update{'s' if behind != 1 else ''} behind."


def refusal_line(why: update.Refusal, names: list[str] | None = None) -> str:
    line = f"I can't update: {why.spoken}"
    if why is update.Refusal.UNTRACKED_IN_THE_WAY and (named := update.blocking_names(names or [])):
        line += f" ({named})"
    return line + "."


class UpdateByVoice:
    """The voice commands and the hand-over of `SelfUpdateSkill`, which sets the attributes these use."""

    # -- by voice

    def match(self, text: str) -> str | None:
        t = _plain(text)
        if _STATUS.fullmatch(t):
            return "status"
        if _UPDATE.fullmatch(t):
            return "update"
        return None

    def tier_for(self, request: object) -> Tier:
        return Tier.SAFE if request == "status" else Tier.CONFIRM

    def take_question(self, busy: bool = False) -> Question | None:
        question, self._question = self._question, None
        return question

    async def run(self, ctx: SkillContext, request: str) -> str:
        self._ctx = ctx
        self._question = None
        found = await self._read(fetch_first=True, limit=ASK_FETCH)
        status = found if found is not None and found.fetched else self._known()
        if status is None or status.behind is None:
            return SAID_UNKNOWN
        if request == "status":
            return behind_line(status.behind)
        return await self._ask_to_update(status)

    async def _ask_to_update(self, status: update.UpdateStatus) -> str:
        if not status.behind:
            return "I'm already up to date."
        if not update.is_idle(self._ctx.assistant if self._ctx else None, self._ctx.hub if self._ctx else None,
                              check_face=False):
            return refusal_line(update.Refusal.BUSY)
        why = await asyncio.to_thread(update.precheck, self.root)
        if why is not None:
            names = await asyncio.to_thread(update.in_the_way, self.root) \
                if why is update.Refusal.UNTRACKED_IN_THE_WAY else None
            return refusal_line(why, names)
        self._question = Question("", self._answer)
        return f"I'm {status.behind} update{'s' if status.behind != 1 else ''} behind. " \
               "I'll restart once. Update now?"

    async def _answer(self, yes: bool) -> str:
        if not yes:
            return SAID_NOT_NOW
        why = await asyncio.to_thread(update.precheck, self.root)  # a moment has passed: look again
        if why is not None:
            return refusal_line(why)
        if self._handing_over or (self._handoff_task is not None and not self._handoff_task.done()):
            return "I'm already on it."
        self._handoff_task = asyncio.create_task(self._hand_over_when_quiet("voice"), name="arvex-self-update-go")
        self._handoff_task.add_done_callback(_log_failure)
        return SAID_CONFIRMED

    async def _hand_over_when_quiet(self, trigger: str) -> None:
        """After the spoken yes: let the reply end, then hand over. Gives up (and says nothing) after a minute."""
        waited = 0.0
        while not update.is_idle(self._ctx.assistant, self._ctx.hub):
            if waited >= HANDOFF_WAIT:
                log.warning("The update waited %.0f s for ARVEX to be quiet and was dropped", HANDOFF_WAIT)
                return
            await self.sleep(0.5)
            waited += 0.5
        if not await self._hand_over(trigger):
            say = getattr(self._ctx.assistant, "say", None)
            if say is not None:
                await say(SAID_CANT_START)

    # -- the hand-over

    async def _hand_over(self, trigger: str) -> bool:
        """Start the updater, show the face asleep, and close ARVEX. False if the updater couldn't start."""
        if self._handing_over:
            return False
        self._handing_over = True
        try:
            await asyncio.to_thread(self.spawn, os.getpid(), trigger)
        except OSError as exc:
            self._handing_over = False
            log.error("Couldn't start the updater (%s). Nothing has changed.", type(exc).__name__)
            return False
        hub = self._ctx.hub if self._ctx else None
        if hub is not None:
            with contextlib.suppress(Exception):
                await hub.set_state(SLEEPING)
        lifeline.mark_update()
        try:
            self.exit()
        except Exception as exc:  # noqa: BLE001 - the updater gives up on its own after waiting
            self._handing_over = False
            lifeline.clear_update()
            log.error("Couldn't close ARVEX for the update (%s)", type(exc).__name__)
            return False
        return True


def _log_failure(task: asyncio.Task) -> None:
    if not task.cancelled() and task.exception() is not None:
        log.error("The self-update stopped: %s", type(task.exception()).__name__)
