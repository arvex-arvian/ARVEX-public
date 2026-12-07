"""Progress, credits and the last video's ledger for the Flow clips skill (`shorts_clips.py`): methods of `ClipsSkill`,
kept here so the skill module stays short."""

from __future__ import annotations

import asyncio
import logging
from collections.abc import AsyncIterator

from ..youtube import flow, storyboard
from ..youtube.flow import FlowError, LogUnreadable
from ..youtube.flow_driver import FlowDriver
from ._shorts_clips_common import (
    CL_ACK,
    CL_BUSY,
    CL_CREDITS,
    CL_CREDITS_RUNNING,
    CL_LAST,
    CL_LAST_NONE,
    CL_LAST_UNREAD,
    CL_NOT_RUNNING,
    CL_PAGE_CHANGED,
    CL_PROGRESS,
    CL_UNREACHABLE,
    STOP_LINES,
    ActiveRun,
    _diff_said,
)

log = logging.getLogger(f"{__package__}.shorts_clips")  # the skill's own logger, as before the split


class StatusMixin:
    # --- progress and credits (the page is never touched while a run is going) ---

    def _run_rows(self) -> tuple[ActiveRun, list[dict]] | None:
        run = self.active
        if run is None:
            return None
        try:
            rows = [r for r in flow.read_log(run.folder) if r["shot"] in run.chain.shots]
        except (OSError, ValueError):
            rows = []
        return run, rows

    def _progress(self) -> str:
        found = self._run_rows()
        if found is None:
            return self.final or CL_NOT_RUNNING
        run, rows = found
        made = sum(1 for r in rows if r.get("state") == flow.OK)
        return CL_PROGRESS.format(n=min(made + 1, len(run.chain.shots)), total=len(run.chain.shots),
                                  spent=sum(int(r.get("cost") or 0) for r in rows))

    async def _credits(self) -> AsyncIterator[str]:
        found = await asyncio.to_thread(self._run_rows)
        if found is not None:
            run, rows = found
            done = [r for r in rows if r.get("credits_after") is not None]
            if done:
                last = max(done, key=lambda r: r["shot"])
                yield CL_CREDITS_RUNNING.format(left=last["credits_after"], n=last["shot"])
            else:
                yield CL_BUSY.format(n=1, total=len(run.chain.shots))
            return
        yield CL_ACK
        driver = self._new_driver()
        try:
            await driver.open()
            left = await driver.credits_left()
            cost = await self._cost(driver)
        except FlowError as exc:
            yield STOP_LINES.get(exc.code, CL_PAGE_CHANGED).format(n=0, cost=0, planned=0)
            return
        except Exception as exc:  # noqa: BLE001 - a broken browser is a spoken line, never a crash
            log.warning("Flow credits check failed (%s)", type(exc).__name__)
            yield CL_UNREACHABLE
            return
        yield CL_CREDITS.format(left=left, cost=cost, clips=left // cost if cost else 0)

    def _last(self) -> str:
        """The latest Short's ledger against its estimate. Flow is never opened."""
        folder = storyboard.latest(self.shorts_root)
        try:
            rows = flow.safe_rows(folder) if folder is not None else []
        except LogUnreadable:
            return CL_LAST_UNREAD
        if not rows:
            return CL_LAST_NONE
        tally = flow.credit_tally(rows)
        clips = f"{tally.attempted} clip{'' if tally.attempted == 1 else 's'}"
        return CL_LAST.format(real=tally.real, clips=clips, diff_said=_diff_said(tally))

    def _new_driver(self) -> FlowDriver:
        assert self._factory is not None
        self._driver = self._factory()
        return self._driver

    async def _cost(self, driver: FlowDriver) -> int:
        cost = await driver.clip_cost(self.model)
        if cost <= 0:
            raise flow.FlowCostUnread("cost is not a number")
        return cost
