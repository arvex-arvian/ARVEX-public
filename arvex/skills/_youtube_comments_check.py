"""The YouTube comments skill's "any new comments?" check, Claude sort and reading the drafts aloud, as a mixin
(split from youtube_comments.py, #1747)."""

from __future__ import annotations

import asyncio
import logging
import uuid
from collections.abc import AsyncIterator

from ..text import clean_for_speech
from ..tools.base import wrap_untrusted
from ..vault.redact import REDACTOR
from ..youtube import slots
from ..youtube.comments import (
    CATEGORIES,
    FALLBACK_REPLY,
    GUIDE,
    MAX_COMMENT,
    YouTubeComment,
    check_draft,
    presort,
    speakable_name,
)
from . import SkillContext
from ._youtube_comments_lines import Batch, Draft, counts_line
from ._youtube_comments_words import (
    DRAFT_SYSTEM,
    READ_AT_ONCE,
    SAID_CHECKING,
    SAID_DRAFTS,
    SAID_END,
    SAID_NONE_NEW,
    SAID_NOT_CONNECTED,
    SAID_SORT_FAILED,
    SORT_MAX_TOKENS,
    SORT_TIMEOUT,
    SORT_TOOL,
)
from .pc import say_number

log = logging.getLogger("arvex.skills.youtube_comments")  # one logger name for the skill, as before (#1747)


class _CheckMixin:
    """Sorts and drafts a new batch of comments and reads the drafts aloud."""

    async def _check(self, ctx: SkillContext) -> AsyncIterator[str]:
        if self.client is None:
            yield SAID_NOT_CONNECTED
            return
        yield SAID_CHECKING
        comments = await self._fetch()
        if isinstance(comments, str):
            yield comments
            return
        if not comments:
            self.batch = None
            yield SAID_NONE_NEW
            return
        guides = await self._guide_drafts([c for c in comments if presort(c) == GUIDE])
        sorted_ = await self._sort(ctx, [c for c in comments if presort(c) != GUIDE])
        if sorted_ is None:
            yield SAID_SORT_FAILED
            return
        cats = {c: 0 for c in (*CATEGORIES, GUIDE)}
        drafts: list[Draft] = []
        held: list[YouTubeComment] = []
        no_draft = no_guide = 0
        for comment in comments:
            if presort(comment) == GUIDE:
                cats[GUIDE] += 1
                if comment.id in guides:
                    drafts.append(guides[comment.id])
                    drafts[-1].n = len(drafts)
                else:  # no guide link for its channel, or the viewer already has one: held, no draft
                    held.append(comment)
                    no_guide += 1
                continue
            category, reply = sorted_.get(comment.id, ("spam", ""))
            cats[category] += 1
            if category in ("spam", "rude"):
                held.append(comment)
                continue
            draft = check_draft(reply)
            if draft is None:
                no_draft += 1
                continue
            drafts.append(Draft(len(drafts) + 1, comment.id, comment.author, draft))
        await self._hold(held)
        self.batch = Batch(uuid.uuid4().hex, drafts)
        log.info("YouTube comments: %d new, %d drafts", len(comments), len(drafts))
        yield counts_line(cats)
        if no_draft:
            yield f"I left {say_number(no_draft)} without a draft."
        if no_guide:
            yield (f"I set aside {say_number(no_guide)} guide request{'s' if no_guide > 1 else ''} with no reply: "
                   "no guide link for that channel, or the viewer already has one.")
        if drafts:
            yield SAID_DRAFTS
            for line in self._read_drafts():
                yield line

    async def _sort(self, ctx: SkillContext, comments: list[YouTubeComment]) -> dict[str, tuple[str, str]] | None:
        """{comment id: (category, reply)}. Links are spam without a call; an unknown answer is spam too."""
        result = {c.id: ("spam", "") for c in comments if presort(c) == "spam"}
        rest = [c for c in comments if c.id not in result]
        if not rest:
            return result
        brain = getattr(ctx.assistant, "brain", None)
        client = getattr(brain, "client", None)
        if client is None:
            return None
        user = getattr(ctx.settings, "user_name", "Dilshan") or "Dilshan"
        model = getattr(ctx.settings, "summary_model", None) or getattr(brain, "model", None)
        system = DRAFT_SYSTEM.replace("USER", user).replace("FALLBACK", FALLBACK_REPLY)
        body = "\n".join(f"id {c.id}: " + wrap_untrusted(REDACTOR.scrub(c.text[:MAX_COMMENT]), "youtube")
                         for c in rest)
        try:
            response = await asyncio.wait_for(client.beta.messages.create(
                model=model, system=system, max_tokens=SORT_MAX_TOKENS, tools=[SORT_TOOL],
                tool_choice={"type": "tool", "name": SORT_TOOL["name"]},
                messages=[{"role": "user", "content": body}]), SORT_TIMEOUT)
        except Exception as exc:  # never the comments or the reply in the log
            log.warning("Sorting YouTube comments failed (%s)", type(exc).__name__)
            return None
        items = next((getattr(b, "input", {}) or {} for b in response.content
                      if getattr(b, "type", "") == "tool_use"), {}).get("items")
        ids = {c.id for c in rest}
        for entry in items if isinstance(items, list) else []:
            if not isinstance(entry, dict) or entry.get("id") not in ids:
                continue
            category = entry.get("category") if entry.get("category") in CATEGORIES else "spam"
            reply = entry.get("reply") if isinstance(entry.get("reply"), str) else ""
            result[entry["id"]] = (category, reply if category in ("question", "praise") else "")
        for c in rest:
            result.setdefault(c.id, ("spam", ""))  # missing from the answer: held, never answered
        return result

    def _read_drafts(self) -> list[str]:
        batch = self.batch
        if batch is None:
            return []
        chunk = batch.unread()[:READ_AT_ONCE]
        lines = []
        for d in chunk:
            name = speakable_name(d.author)
            text = f"the {slots.CHANNEL_NAMES.get(d.guide, '')} guide link." if d.guide else d.text  # no URL aloud
            lines.append(clean_for_speech(f"Reply {say_number(d.n)}, to {name or 'a viewer'}: {text}"))
            d.read = True
        more = len(batch.unread())
        if more:
            lines.append(f"That's {say_number(len(chunk))}. {say_number(more).capitalize()} more "
                         f"{'is' if more == 1 else 'are'} waiting. Say 'read the rest' to hear them.")
        else:
            lines.append(SAID_END)
        return lines
