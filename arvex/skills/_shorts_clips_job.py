"""The background clip chain of the Flow clips skill (`shorts_clips.py`) and how it ends: methods of `ClipsSkill`,
kept here so the skill module stays short."""

from __future__ import annotations

import asyncio
import logging

from ..youtube import flow, preview
from ..youtube.flow import ChainResult, LogUnreadable
from ..youtube.flow_driver import FlowDriver
from ._shorts_clips_common import (
    CL_BREAKDOWN,
    CL_DONE,
    CL_DONE_UNREAD,
    CL_NOTHING_SPENT,
    CL_PAGE_CHANGED,
    CL_TALLY,
    CL_TALLY_BARE,
    PUSH_REPORT,
    STOP_LINES,
    ActiveRun,
    _channel_name,
    _diff_said,
    _push_topic,
    _shot_note,
)

log = logging.getLogger(f"{__package__}.shorts_clips")  # the skill's own logger, as before the split


class JobMixin:
    # --- the job ---

    async def _job(self, run: ActiveRun, driver: FlowDriver, board: dict) -> None:
        result = ChainResult(total=len(run.chain.shots), stop="killed")
        try:
            result = await flow.run_chain(run.folder, driver, run.chain, run.stop, cap=self.cap, now=self._now,
                                          runner=self._runner, model=self.model)
        except LogUnreadable:
            result = ChainResult(total=result.total, stop="log_unreadable")
        except asyncio.CancelledError:
            raise  # the kill switch: `finally` writes what is known
        except Exception as exc:  # noqa: BLE001 - one broken run never stops ARVEX
            log.warning("Flow clip chain failed (%s)", type(exc).__name__)
            result = ChainResult(total=result.total, stop="page_changed")
        finally:
            self._finish(run, board, result)

    def _finish(self, run: ActiveRun, board: dict, result: ChainResult) -> None:
        """The ledger's truth into the report, the line for later, the one push. Never raises."""
        try:
            rows = [r for r in flow.read_log(run.folder) if r["shot"] in run.chain.shots]
        except (OSError, ValueError):
            rows = []
        spent = sum(int(r.get("cost") or 0) for r in rows)  # a killed run's started row counts as spent
        result.spent = max(result.spent, spent)
        result.made = sum(1 for r in rows if r.get("state") == flow.OK)
        try:
            flow.write_report(run.folder, str(board.get("topic") or ""), result, rows, chain=run.chain)
        except OSError as exc:
            log.warning("Couldn't write the Flow report (%s)", type(exc).__name__)
        tally = flow.credit_tally(rows)  # no rows (an unreadable ledger): no breakdown to give
        pushed = bool(result.spent and tally.shots) and getattr(self._ctx, "notifier", None) is not None
        self.final = self._final_line(result, tally, pushed)
        self.active = None
        if pushed:
            self._push(run, board, result, tally)

    def _final_line(self, result: ChainResult, tally: flow.CreditTally, pushed: bool) -> str:
        if result.stop is None:
            line = CL_DONE if tally.after is not None else CL_DONE_UNREAD
            return line.format(n=result.made, real=tally.real, diff_said=_diff_said(tally), after_real=tally.after)
        said = self._stop_said(result.stop, result.stop_shot or 0, result.made, result.detail.get("cost", 0),
                               result.detail.get("planned", 0))
        if not (result.made or result.spent):
            return f"{said} {CL_NOTHING_SPENT}"
        if not tally.shots:
            return f"{said} {CL_TALLY_BARE.format(made=result.made, total=result.total, spent=result.spent)}"
        tallied = CL_TALLY.format(made=result.made, total=result.total, spent=tally.real, diff_said=_diff_said(tally))
        return f"{said} {tallied}{CL_BREAKDOWN if pushed else ''}"

    @staticmethod
    def _stop_said(code: str, shot: int, made: int, cost: int, planned: int) -> str:
        return STOP_LINES.get(code, CL_PAGE_CHANGED).format(n=shot, cost=cost, planned=planned)

    def _push(self, run: ActiveRun, board: dict, result: ChainResult, tally: flow.CreditTally) -> None:
        """One push for a run that spent credits: what each shot used against the estimate. The channel, the topic,
        numbers and the link, never prompts, file paths or account details."""
        notifier = self._ctx.notifier  # type: ignore[union-attr]
        link = preview.push_link(self.phone_host, run.folder.path.name)
        text = PUSH_REPORT.format(
            name=_channel_name(board), outcome="ready" if result.stop is None else "stopped", topic=_push_topic(board),
            shots=" ".join(_shot_note(s) for s in tally.shots), real=tally.real,
            part=" (part estimate)" if tally.part_estimate else "", attempted=tally.attempted,
            planned=len(run.chain.shots), est=tally.estimated, diff=flow.difference_note(tally),
            after_real="unknown" if tally.after is None else tally.after, link=f" {link}" if link else "")
        task = asyncio.get_running_loop().create_task(notifier.notify(text), name="arvex-flow-push")
        self._tasks.add(task)
        task.add_done_callback(self._push_done)

    def _push_done(self, task: asyncio.Task) -> None:
        self._tasks.discard(task)
        if not task.cancelled() and task.exception() is not None:
            log.warning("The Flow clips push failed (%s)", type(task.exception()).__name__)
