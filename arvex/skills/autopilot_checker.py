"""The autopilot skill's background checker loop (#1745: moved out of autopilot.py)."""

from __future__ import annotations

import asyncio
import logging

log = logging.getLogger("arvex.skills.autopilot")  # the old logger name, so log records read as before #1745


class AutopilotCheckerMixin:
    """_ensure_checker and _check_loop of AutopilotSkill (#1745)."""

    # -- the background checker

    def _ensure_checker(self) -> None:
        if self._task is not None and not self._task.done():
            return
        try:
            loop = asyncio.get_running_loop()
        except RuntimeError:
            return  # no loop (a test calling tick() itself)
        self._task = loop.create_task(self._check_loop(), name="arvex-autopilot")
        self._task.add_done_callback(_log_failure)

    async def _check_loop(self) -> None:
        while self.routine.on:
            try:
                await self.routine.tick()
            except Exception as exc:  # noqa: BLE001 - one bad pass never stops the autopilot
                log.warning("The autopilot check failed (%s)", type(exc).__name__)
            try:
                await self.plan_if_due()
                await self.extra_short()
            except Exception as exc:  # noqa: BLE001 - a planner problem never stops the autopilot
                log.warning("The autopilot plan failed (%s)", type(exc).__name__)
            try:
                await self.remind()
            except Exception as exc:  # noqa: BLE001 - a failed reminder never stops the autopilot
                log.warning("The OK reminder failed (%s)", type(exc).__name__)
            await asyncio.sleep(self.interval)


def _log_failure(task: asyncio.Task) -> None:
    if not task.cancelled() and task.exception() is not None:
        log.error("The autopilot checker stopped", exc_info=task.exception())
