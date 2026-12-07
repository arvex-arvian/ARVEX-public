"""One weekly Short from script to the final-OK queue, and the summary push (split from weekly_shorts.py, #1747)."""

from __future__ import annotations

import asyncio
import logging
from datetime import date
from pathlib import Path
from typing import Any

from ..autopilot import jobs as autopilot_jobs
from ..youtube import channels, preview, week
from ..youtube.channels import CHANNELS
from ..youtube.edit import EditError
from ..youtube.ffmpeg import FfmpegError
from ..youtube.plan import ShortFolder
from ..youtube.review import check_content_rules, check_facts_sourced
from ..youtube.upload import OK_REF
from ..youtube.voiceover import VoiceoverFailed
from . import SkillContext, env_str
from ._weekly_shorts_text import (
    _STAGE,
    _TONE,
    ATTEMPTS,
    JOKE_WORDS,
    PUSH_BODY,
    PUSH_BUDGET,
    PUSH_TITLE,
    SHORT_EXTRA,
    BatchResult,
)
from .shorts import ScriptFailed, _fill, count_words

log = logging.getLogger("arvex.skills.weekly_shorts")  # one logger name for the skill, as before


class OneShort:
    """Mixed into `WeeklyShortsSkill`: making one Short, and the push for the Shorts made."""

    async def _one(self, ctx: SkillContext, shorts: Any, visuals: Any, item: week.Item, template: Any,
                   monday: date, result: BatchResult) -> str:
        """One Short, from script to the final-OK queue. Sets the item's status and returns it."""
        channel = channels.by_id(item.channel)
        assert channel is not None
        if shorts is None or not item.topic:
            item.status, item.reason = week.SKIPPED, "script"
            return item.status
        extra = _fill(SHORT_EXTRA, name=channel.name, tone=_TONE[channel.id], tip=item.tip, source=item.source)
        for _ in range(ATTEMPTS):
            try:
                folder, script = await shorts.write_draft(ctx, item.topic, template, channel, extra, push=False)
            except (ScriptFailed, OSError):
                item.status, item.reason = week.SKIPPED, "script"
                continue
            item.folder = folder.name
            if await asyncio.to_thread(self._rules_ok, folder, script, item):
                break
            await self._discard(item)
            item.status, item.reason = week.SKIPPED, "rules"
        else:  # both tries failed: skipped, and named in the result line
            return item.status
        try:
            await asyncio.to_thread(week.write_manifest, folder, {
                "version": 1, "channel": channel.id, "week": monday.isoformat(), "template": item.template,
                "joke": script.joke, "tip": {"text": item.tip, "sources": [item.source]},
                "post": {"date": item.post_date, "slot": item.slot}})
            await shorts.voice_latest(ctx, folder)
        except (VoiceoverFailed, FfmpegError, OSError) as exc:
            return await self._failed(item, "voice", exc, result)
        if visuals is None:
            return await self._failed(item, "edit", None, result)
        try:
            await visuals.build_short(ShortFolder(folder))
        except (EditError, FfmpegError, OSError) as exc:
            return await self._failed(item, "edit", exc, result)
        item.status, item.reason = week.MADE, ""  # before the await: a cut-off must not remove a queued Short
        await asyncio.shield(autopilot_jobs.ask_ok("upload", f"the new {channel.name} Short, {item.topic}",
                                                   ref=OK_REF + folder.name))
        return item.status

    async def _failed(self, item: week.Item, stage: str, exc: Exception | None, result: BatchResult) -> str:
        if isinstance(exc, FfmpegError) and "isn't installed" in str(exc):
            result.no_ffmpeg = True
        log.warning("Weekly Shorts: a Short failed %s (%s); it is dropped.", _STAGE[stage],
                    type(exc).__name__ if exc else "no video tool")
        await self._discard(item)
        item.status, item.reason = week.FAILED, stage
        return item.status

    @staticmethod
    def _rules_ok(folder: Path, script: Any, item: week.Item) -> bool:
        """The joke and the tip are there and the existing checks pass: one joke line of 15 words or fewer that
        is a line of the script and not its hook, the tip's source among the facts, every fact sourced, and the
        channel rules (our own cast, no real accounts, no money promise)."""
        joke = " ".join(script.joke.split())
        lines = [" ".join(line.split()) for line in [*script.point, script.end_line]]
        if not joke or count_words(joke) > JOKE_WORDS or joke not in lines or joke == " ".join(script.hook.split()):
            return False
        if not item.source or item.source not in {f.url for f in script.facts}:
            return False
        shown = ShortFolder(folder)
        return check_facts_sourced(shown).passed is True and check_content_rules(shown).passed is True

    async def _push_ready(self, ctx: SkillContext, plan: week.WeekPlan) -> None:
        """One push for the Shorts made and not yet announced, this run's or an earlier cut-off run's. Each
        Short's own "Short ready" push is marked as sent only after this one went out, so none follows it."""
        fresh = [i for i in plan.items if i.status == week.MADE and i.folder and not i.pushed]
        notifier = getattr(ctx, "notifier", None)
        if not fresh or notifier is None:
            return
        host = env_str("ARVEX_PHONE_HOST", "")
        counts = ", ".join(f"{c.name} {n}" for c in CHANNELS if (n := sum(1 for i in fresh if i.channel == c.id)))
        links = " ".join(link for i in fresh if (link := preview.push_link(host, i.folder)))
        text = f"{PUSH_TITLE.format(n=len(fresh))}. {PUSH_BODY.format(counts=counts)}" + (f" {links}" if links else "")
        try:
            await notifier.notify(text, budget=PUSH_BUDGET)
        except Exception as exc:  # the Shorts are made either way; the next run tries the push again
            log.warning("The weekly Shorts push failed (%s)", type(exc).__name__)
            return
        for item in fresh:
            item.pushed = True
            try:
                await asyncio.to_thread(preview.claim_push, self.shorts_root, item.folder)
            except OSError as exc:
                log.warning("Couldn't record a Short ready push (%s)", type(exc).__name__)
        await self._save(plan)
