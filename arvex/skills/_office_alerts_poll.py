"""The office alerts poller: start, stop, save and back off (moved out of `office_alerts.py`, #1751)."""

from __future__ import annotations

import asyncio
import json
import logging
from datetime import datetime
from pathlib import Path

from ..watch.gitea import GiteaClient
from ..watch.office_read import PARTS
from ..watch.office_requests import give_back
from .office_updates import save_state

log = logging.getLogger("arvex.skills.office_alerts")

POLL_SECONDS = 120.0
MAX_BACKOFF = 1800.0  # seconds: the longest wait after Gitea keeps failing
_LIMITED = (401, 403, 429)  # no access or rate limited: wait the longest at once


class OfficeAlertsPoller:
    """The background poll of `OfficeAlertsSkill`; the skill itself supplies `tick()` and the state."""

    gitea: GiteaClient | None
    state_path: Path | None
    requests_path: Path | None
    state: dict
    interval: float
    _task: asyncio.Task | None
    _failing: set[str]
    _unreached: bool = False  # #2132: no part reached Gitea, one outage until every part answers
    _save_lock: asyncio.Lock

    async def close(self) -> None:
        task, self._task = self._task, None
        while task is not None and not task.done():  # see pc_health.close (#946)
            task.cancel()
            await asyncio.wait({task}, timeout=0.1)
        if self.gitea is not None:
            await self.gitea.close()

    async def _save(self) -> None:
        if self.state_path is None:
            return
        text = json.dumps(self.state)
        async with self._save_lock:
            try:
                await asyncio.to_thread(save_state, self.state_path, text)
            except OSError as exc:
                log.warning("Couldn't save the office alerts (%s); they last until ARVEX restarts.",
                            type(exc).__name__)

    # -- the poller

    def _ensure_poller(self) -> None:
        if self._task is not None and not self._task.done():
            return
        try:
            loop = asyncio.get_running_loop()
        except RuntimeError:
            return  # no loop (a test calling tick() itself)
        self._task = loop.create_task(self._poll_loop(), name="arvex-office-alerts")
        self._task.add_done_callback(_log_failure)

    async def _poll_loop(self) -> None:
        while self.mode != "off":
            try:
                await self.tick()
            except Exception as exc:  # noqa: BLE001 - one bad poll never stops the poller
                log.warning("An office alerts poll failed (%s)", type(exc).__name__)
            await self._sleep(self.interval)

    async def _give_back(self, taken: dict[int, datetime], now: datetime) -> None:
        """Put taken tickets back when their line wasn't told, so a later poll tells it."""
        if not taken or self.requests_path is None:
            return
        try:
            await asyncio.to_thread(give_back, self.requests_path, taken, now)
        except OSError as exc:  # lost: one missed line is better than a poll that fails
            log.warning("Couldn't put the office requests back (%s)", type(exc).__name__)

    def _track_failures(self, failed: dict[str, int | None]) -> None:
        """One warning when a part starts failing, and the wait between polls doubles while all of them fail.

        #2132: every part at status None is Gitea not reached at all (down, asleep): one outage, not four parts. One
        line when it starts and one on the first poll where any part answers (even with an error status); during it a
        part already failing stays failing so it doesn't warn twice. A part at None while others answer (a wrong-shape
        answer, one call timing out) is that part's own problem: it warns by name and the polls keep POLL_SECONDS.
        Before, each part warned on its own each time it flapped (about 95 lines)."""
        unreached = {part for part, status in failed.items() if status is None}
        if unreached >= set(PARTS):
            if not self._unreached:
                self._unreached = True
                log.warning("Office alerts can't reach Gitea; polling less often until it answers")
        elif self._unreached:  # a part answered: Gitea is reached, parts still at None warn by name below
            self._unreached = False
            log.info("Office alerts reach Gitea again")
        for part in failed:
            if part not in self._failing and not (self._unreached and part in unreached):
                self._failing.add(part)
                log.warning("Office alerts can't read Gitea %s (status %s)", part, failed[part])
        for part in self._failing - set(failed):
            self._failing.discard(part)
            log.info("Office alerts can read Gitea %s again", part)
        if len(failed) < len(PARTS):
            self.interval = POLL_SECONDS
        elif any(s in _LIMITED for s in failed.values()):
            self.interval = MAX_BACKOFF
        else:
            self.interval = min(self.interval * 2, MAX_BACKOFF)


def _log_failure(task: asyncio.Task) -> None:
    if not task.cancelled() and task.exception() is not None:
        log.error("The office alerts poller stopped", exc_info=task.exception())
