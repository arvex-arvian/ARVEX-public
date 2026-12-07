"""Office updates: the poller the skill runs while it is on (split from office_updates.py, #1747)."""

from __future__ import annotations

import asyncio
import logging
from typing import Any

from ..notify import Urgency
from ..watch.github import GitHubError
from ._office_updates_collect import collect
from ._office_updates_events import (
    _LIMITED,
    MAX_BACKOFF,
    MAX_ITEMS,
    MAX_LINES,
    NEEDS_ME_PARTS,
    NOTIFY_TIMEOUT,
    PARTS,
    POLL_SECONDS,
    PULLS_PAGE,
    STALE,
    _iso,
    _time,
    line,
    summary,
)
from .office_status import WAITING

log = logging.getLogger("arvex.skills.office_updates")  # one logger name for the skill, as before (#1747)


class _PollerMixin:
    """The poller half of `OfficeUpdatesSkill`; the state it reads is set up in the skill's `__init__`."""

    # -- the poller

    def _ensure_poller(self) -> None:
        if self._task is not None and not self._task.done():
            return
        try:
            loop = asyncio.get_running_loop()
        except RuntimeError:
            return  # no loop (a test calling tick() itself)
        self._task = loop.create_task(self._poll_loop(), name="arvex-office-updates")
        self._task.add_done_callback(_log_failure)

    async def _poll_loop(self) -> None:
        while self.mode != "off":
            try:
                await self.tick()
            except Exception as exc:  # noqa: BLE001 - one bad poll never stops the poller
                log.warning("An office updates poll failed (%s)", type(exc).__name__)
            await self._sleep(self.interval)

    async def _get(self, part: str) -> Any:
        gh = self.client
        assert gh is not None
        repo = gh.repo
        if part == "pulls":
            return await gh.get(f"/repos/{repo}/pulls", {"state": "all", "sort": "updated", "direction": "desc",
                                                         "per_page": PULLS_PAGE})
        if part == "checks":
            return await gh.get(f"/repos/{repo}/commits/main/check-runs", {"per_page": 100})
        if part == "waiting":
            return await gh.get("/search/issues", {"q": f"repo:{repo} is:issue is:open label:{','.join(WAITING)}",
                                                   "per_page": MAX_ITEMS})
        try:
            return await gh.get(f"/repos/{repo}/releases/latest")
        except GitHubError as exc:
            if exc.status == 404:
                return {}  # the repository has no release yet
            raise

    async def tick(self) -> list[str]:
        """One poll: tell what is new. Returns the lines sent. Never speaks an error."""
        notifier = self._ctx.notifier
        if self.mode == "off" or self.client is None or notifier is None:
            return []  # the notifier is attached after skills start; wait rather than lose an update
        mode, generation = self.mode, self._generation
        now = self._now()
        last_ok = _time(self.state["last_ok"])
        if last_ok is not None and now - last_ok > STALE:
            self.state["seeded"] = []  # ARVEX was off for a day: start again from now, quietly
        parts = NEEDS_ME_PARTS if mode == "needs_me" else PARTS
        found = await asyncio.gather(*(self._get(p) for p in parts), return_exceptions=True)
        for answer in found:
            if isinstance(answer, BaseException) and not isinstance(answer, Exception):
                raise answer  # a cancel (or worse) is never swallowed
        if generation != self._generation:
            return []  # the mode changed while GitHub answered: the next poll starts afresh
        answers = dict(zip(parts, found, strict=True))
        self._track_failures(answers)
        if all(isinstance(a, Exception) for a in answers.values()):
            return []
        events, self.state = collect(answers, self.state, mode, now)
        self.state["last_ok"] = _iso(now)
        await self._save()  # saved before telling: a crash mid-line never tells it twice
        if not events:
            return []
        lines = [line(e) for e in events] if len(events) <= MAX_LINES else [summary(events, mode == "needs_me")]
        for text in lines:
            try:
                await asyncio.wait_for(notifier.notify(text, Urgency.NORMAL), NOTIFY_TIMEOUT)
            except Exception as exc:  # noqa: BLE001 - it is saved as told already
                log.warning("An office update could not be sent (%s)", type(exc).__name__)
        return lines

    def _track_failures(self, answers: dict[str, Any]) -> None:
        """One warning when a call starts failing, and the wait between polls doubles while all of them fail."""
        statuses: list[int | None] = []
        for part, answer in answers.items():
            if isinstance(answer, Exception):
                status = answer.status if isinstance(answer, GitHubError) else None
                statuses.append(status)
                if part not in self._failing:
                    self._failing.add(part)
                    log.warning("Office updates can't read GitHub %s (status %s)", part, status)
            elif part in self._failing:
                self._failing.discard(part)
                log.info("Office updates can read GitHub %s again", part)
        if len(statuses) < len(answers):
            self.interval = POLL_SECONDS
        elif any(s in _LIMITED for s in statuses):
            self.interval = MAX_BACKOFF
        else:
            self.interval = min(self.interval * 2, MAX_BACKOFF)


def _log_failure(task: asyncio.Task) -> None:
    if not task.cancelled() and task.exception() is not None:
        log.error("The office updates poller stopped", exc_info=task.exception())
