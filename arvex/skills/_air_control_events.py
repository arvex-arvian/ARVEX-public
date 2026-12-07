"""Air Control (#1209): the worker thread's side of the skill. Part of air_control.py.

`_should_run` is asked every frame on the worker thread; `_changed` hops each mode change onto the event loop,
where `_on_mode` tells the face and, for a stop the owner didn't just ask for, says the hand-back line.
"""

from __future__ import annotations

import asyncio
import logging
from collections.abc import Coroutine
from typing import TYPE_CHECKING, Any

from ._air_control_words import HAND_BACK, PAUSED

if TYPE_CHECKING:
    from ..aircontrol import AirControl
    from .air_control import AirControlSkill

log = logging.getLogger(__name__)

# Stops whose line is already said: "voice" (the reply is the hand-back line) and "quit" (close() says it).
QUIET_STOPS = ("voice", "quit")


class AirControlEvents:
    def _should_run(self: AirControlSkill) -> str | None:
        """A stop reason, or None to keep going. Runs on the worker thread: plain reads only."""
        if self._prefs is not None and not self._prefs.enabled:
            return "camera"
        assistant = self._ctx.assistant if self._ctx is not None else None
        pause = getattr(assistant, "pause", None)
        if pause is not None and pause.paused:  # the stop hotkey, "emergency stop" and the face's stop button
            return "kill"
        return None

    def _changed(self: AirControlSkill, worker: AirControl | None, mode: str, reason: str) -> None:
        loop = self._loop
        if loop is None or loop.is_closed():
            return
        try:
            loop.call_soon_threadsafe(self._on_mode, worker, mode, reason)
        except RuntimeError:  # the loop closed between the check and the call: ARVEX is quitting
            pass

    def _on_mode(self: AirControlSkill, worker: AirControl | None, mode: str, reason: str) -> None:
        if worker is None or worker is not self._worker:  # a late report from an earlier session: not ours
            return
        ctx = self._ctx
        if mode == "off":
            self._release_camera()
        hub = ctx.hub if ctx is not None else None
        if hub is not None:
            message = {"type": "air", "mode": mode}
            hub.air = None if mode == "off" else message  # a reconnecting face gets the pill back
            self._spawn(hub.broadcast(message))
        line = HAND_BACK if mode == "off" and reason not in QUIET_STOPS else ""
        if mode == "paused" and reason == "fist":
            line = PAUSED
        if line and ctx is not None and ctx.assistant is not None:
            self._spawn(ctx.assistant.say(line))

    def _spawn(self: AirControlSkill, coro: Coroutine[Any, Any, Any]) -> None:
        task = asyncio.ensure_future(coro)
        self._tasks.add(task)
        task.add_done_callback(self._task_done)

    def _task_done(self: AirControlSkill, task: asyncio.Task) -> None:
        self._tasks.discard(task)
        if not task.cancelled() and task.exception() is not None:
            log.warning("An Air Control task failed (%s)", type(task.exception()).__name__)
