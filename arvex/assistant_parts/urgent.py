"""Stops that go ahead of everything (#1664): the skills' `stop_now` hooks, asked on the raw words before the
heard check, the TTS, the skills or Claude, and with no words for the Stop button and the kill switch.
"""

from __future__ import annotations

import asyncio
import logging

from ..commands import stop_command
from ..skills import Skill
from .helpers import _log_task_failure

log = logging.getLogger("arvex.assistant")

URGENT_TIMEOUT = 1.5  # seconds for one skill's stop; the desk's own /stop call waits 1 s
_running: set[asyncio.Task] = set()  # stops started by the Stop button, kept until done


class UrgentStopMixin:
    """`Assistant` methods that ask every skill to stop something physical at once."""

    async def _urgent_stop(self, text: str | None) -> str | None:
        """Ask every skill's `stop_now` at once. The line to say if one acted, else None. Never raises."""
        hooks = [(s, s.stop_now) for s in getattr(self, "skills", None) or ()  # only skills that have a stop
                 if getattr(type(s), "stop_now", Skill.stop_now) is not Skill.stop_now]
        said = await asyncio.gather(*(self._one_stop(skill, hook, text) for skill, hook in hooks))
        return next((line for line in said if line), None)

    async def _stopped_first(self, text: str) -> str | None:
        """`_urgent_stop` on a turn's words: the line that ends the turn, or None to go on. A kill-switch phrase
        ("ARVEX, stop") still goes on to the kill switch after the stop."""
        said = await self._urgent_stop(text)
        return said if said is not None and stop_command(text) is None else None

    def _urgent_stop_soon(self) -> None:
        """`_urgent_stop(None)` from a sync trigger (the face's Stop button) without waiting for the turn."""
        try:
            loop = asyncio.get_running_loop()
        except RuntimeError:
            return
        task = loop.create_task(self._urgent_stop(None), name="arvex-urgent-stop")
        _running.add(task)
        task.add_done_callback(_running.discard)
        task.add_done_callback(_log_task_failure)

    @staticmethod
    async def _one_stop(skill, hook, text: str | None) -> str | None:
        try:
            return await asyncio.wait_for(hook(text), URGENT_TIMEOUT)
        except asyncio.CancelledError:
            raise
        except asyncio.TimeoutError:
            log.warning("Skill %s took too long to stop", getattr(skill, "name", "?"))
        except Exception as exc:  # noqa: BLE001 - one skill's stop never blocks another's, or the turn
            log.warning("Skill %s couldn't stop (%s)", getattr(skill, "name", "?"), type(exc).__name__)
        return None
