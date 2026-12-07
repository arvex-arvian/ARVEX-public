"""Nova's long video: the guided "review the long video" session. Split from youtube_long.py (#1747)."""

from __future__ import annotations

import asyncio
import logging

from ..youtube import preview
from ..youtube.longvoice import TIMELINE, read_timeline
from ..youtube.policy import Check, item
from ..youtube.review import LONG, Review
from . import SessionIO
from ._youtube_long_files import _spoken_time, latest_long
from ._youtube_long_text import (
    CARD_NAME,
    SAID_ASK_APPROVE,
    SAID_AUTO_OK,
    SAID_FIX_FIRST,
    SAID_KEPT,
    SAID_LONG_APPROVED,
    SAID_NO_LONG,
    SAID_REVIEW_AGAIN_STALE,
    SAID_SAVE_FAILED,
)
from .youtube_review import ReviewSession

log = logging.getLogger("arvex.skills.youtube_long")  # the name it logged under before the split (#1747)


class LongReviewSession(ReviewSession):
    """"Review the long video": the four checks, four questions, then "Approve it?" (CONFIRM tier)."""

    card_name = CARD_NAME

    async def run(self, io: SessionIO) -> str:
        found = await asyncio.to_thread(latest_long, self.root)
        if found is None:
            return SAID_NO_LONG
        review = await asyncio.to_thread(Review, found, LONG)
        results = await asyncio.to_thread(review.results)
        await self._show(review, results)
        failed = [r for r in results if item(r.item_id).check is Check.AUTO and r.passed is not True]
        if failed:
            notes = " ".join(r.note for r in failed if r.note)
            return f"{notes} {SAID_FIX_FIRST}".strip()
        try:
            length = (await asyncio.to_thread(read_timeline, found.path / TIMELINE)).seconds
        except (OSError, ValueError):
            length = 0.0
        script = await asyncio.to_thread(preview.script_of, found)
        title = " ".join(str(script.get("title") or "Nova's long video").split())
        owners = review.owner_items()
        if not await io.say(f"{title}, {_spoken_time(length)}. {SAID_AUTO_OK} {len(owners)} questions."):
            return ""
        for owner in owners:
            if not await io.say(owner.question):
                return SAID_KEPT
            yes = await self._answer(io)
            try:
                await asyncio.to_thread(review.answer, owner.id, yes is True)
            except OSError:
                log.warning("Couldn't save the long video review", exc_info=True)
                return SAID_SAVE_FAILED
            await self._show(review, await asyncio.to_thread(review.results))
            if yes is not True:
                return SAID_KEPT
        if not await io.say(SAID_ASK_APPROVE) or await self._answer(io) is not True:
            return SAID_KEPT
        try:
            ok = await asyncio.to_thread(review.approve)
        except OSError:
            log.warning("Couldn't save the long video approval", exc_info=True)
            return SAID_SAVE_FAILED
        return SAID_LONG_APPROVED if ok else SAID_REVIEW_AGAIN_STALE
