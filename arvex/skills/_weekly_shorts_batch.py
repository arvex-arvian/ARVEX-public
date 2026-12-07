"""The weekly Shorts batch's time limit per Short, planning call and saving (split from weekly_shorts.py, #1747)."""

from __future__ import annotations

import asyncio
import logging
import shutil
from typing import Any

from ..usage import WORK
from ..usage import ledger as usage_ledger
from ..vault.redact import REDACTOR
from ..youtube import week
from ..youtube.channels import CHANNELS
from . import SkillContext
from ._weekly_shorts_text import _FOCUS, PLAN_SYSTEM, PLAN_USER, TIP_CHARS, BatchResult, Draft, _clean
from .shorts import (
    CALL_TIMEOUT,
    FOLDER_RE,
    MAX_TOKENS,
    MAX_TOPIC_WORDS,
    _fill,
    _good_url,
    count_words,
    reply_json,
)

log = logging.getLogger("arvex.skills.weekly_shorts")  # one logger name for the skill, as before


class BatchSteps:
    """Mixed into `WeeklyShortsSkill`: the steps `make_batch` runs."""

    async def _run_one(self, ctx: SkillContext, shorts: Any, visuals: Any, item: week.Item, template: Any,
                       plan: week.WeekPlan, result: BatchResult, seconds: float) -> None:
        """`_one` within `seconds`. A Short cut short is removed, unless it is already in the final-OK queue."""
        try:
            await asyncio.wait_for(self._one(ctx, shorts, visuals, item, template, plan.week, result), seconds)
        except asyncio.TimeoutError:  # not the builtin TimeoutError until Python 3.11
            log.warning("Weekly Shorts: time ran out part way; the Shorts made so far are kept.")
            result.out_of_time = True
            if item.status != week.MADE:
                await self._discard(item)
                item.status, item.reason = week.FAILED, "time"
        except asyncio.CancelledError:
            if item.status != week.MADE:
                await self._discard(item)
                item.status, item.reason = week.FAILED, "time"
            await self._save(plan)
            raise
        else:
            if item.status != week.MADE and item.reason != "time":
                item.tries += 1

    def _client_draft(self, ctx: SkillContext) -> Draft:
        async def draft(system: str, prompt: str) -> str:
            brain = ctx.assistant.brain  # missing: the call fails like an unreachable service
            response = await brain.client.beta.messages.create(
                model=brain.model, system=REDACTOR.scrub(system), max_tokens=MAX_TOKENS,
                messages=[{"role": "user", "content": REDACTOR.scrub(prompt)}])
            usage_ledger.record_api_usage_soon(brain.model, getattr(response, "usage", None), WORK)
            return "".join(b.text for b in response.content if getattr(b, "type", "") == "text")

        return draft

    async def _plan_topics(self, draft: Draft, plan: week.WeekPlan) -> bool:
        """One Claude call for every Short that has no topic yet. False when it couldn't be answered at all."""
        todo = [i for i in plan.items if i.status != week.MADE and not i.topic]
        recent = {c.id: await asyncio.to_thread(week.recent_topics, self.shorts_root, c.id) for c in CHANNELS}
        slots_text = "\n".join(f"{n}. {i.channel}: {_FOCUS[i.channel]}" for n, i in enumerate(todo, 1))
        recent_text = "\n".join(f"{c}: " + ("; ".join(_clean(t, 80) for t in topics) or "none yet")
                                for c, topics in recent.items())
        prompt = _fill(PLAN_USER, slots=slots_text, recent=recent_text)
        try:
            reply = await asyncio.wait_for(draft(PLAN_SYSTEM, prompt), CALL_TIMEOUT)
            entries = reply_json(reply).get("shorts")
        except Exception as exc:  # never the prompt or the reply in the log
            log.warning("Weekly Shorts: the planning call failed (%s)", type(exc).__name__)
            return False
        if not isinstance(entries, list):
            return False
        seen = {c: {t.casefold() for t in topics} for c, topics in recent.items()}
        pool = [e for e in entries if isinstance(e, dict)]
        for item in todo:
            for entry in pool:
                if entry.get("channel") != item.channel:
                    continue
                pool.remove(entry)
                topic, tip, source = _clean(entry.get("topic"), 100), _clean(entry.get("tip"), TIP_CHARS), \
                    _good_url(entry.get("source"))
                if not (topic and tip and source) or not 1 <= count_words(topic) <= MAX_TOPIC_WORDS \
                        or topic.casefold() in seen[item.channel]:
                    continue  # try the next entry for this channel
                item.topic, item.tip, item.source = topic, tip, source
                seen[item.channel].add(topic.casefold())
                break
        await self._save(plan)
        return True

    async def _save(self, plan: week.WeekPlan) -> None:
        try:
            await asyncio.to_thread(week.save, self.shorts_root, plan)
        except OSError as exc:
            log.warning("The week's Shorts plan couldn't be saved (%s)", type(exc).__name__)

    async def _discard(self, item: week.Item) -> None:
        """Remove a Short's unfinished folder, so a Short that never got a video isn't left to be reviewed. Only a
        Short folder directly under the Shorts folder is removed, whatever the plan file says."""
        if not item.folder:
            return
        name, item.folder = item.folder, ""
        folder = self.shorts_root / name
        if FOLDER_RE.match(name) and folder.is_dir() and not folder.is_symlink() \
                and folder.resolve().parent == self.shorts_root.resolve():
            await asyncio.to_thread(shutil.rmtree, folder, True)
