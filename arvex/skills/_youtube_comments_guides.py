"""The YouTube comments skill's fetch, hold and GUIDE drafts, as a mixin (split from youtube_comments.py, #1747)."""

from __future__ import annotations

import asyncio
import logging
import uuid
from collections.abc import AsyncIterator

from ..youtube import slots
from ..youtube.analytics import YouTubeError, YouTubeNotConnected
from ..youtube.comments import (
    FETCH,
    GUIDE,
    MAX_BATCH,
    YouTubeComment,
    check_draft,
    guide_replied,
    guide_reply,
    held_ids,
    hold,
    presort,
)
from ..youtube.upload import video_channels
from ._youtube_comments_lines import Batch, Draft, guides_line
from ._youtube_comments_words import SAID_CHECKING, SAID_NOT_CONNECTED, SAID_UNREACHABLE

log = logging.getLogger("arvex.skills.youtube_comments")  # one logger name for the skill, as before (#1747)


class _GuidesMixin:
    """Reads the new comments, holds the ones set aside and drafts GUIDE replies from the template."""

    async def _fetch(self) -> list[YouTubeComment] | str:
        """The new comments not already held, or what to say when they can't be read."""
        if self.client is None:
            return SAID_NOT_CONNECTED
        try:
            fresh = await self.client.list_new(FETCH)
            skip = await asyncio.to_thread(held_ids, self.held_file)
        except YouTubeNotConnected:
            return SAID_NOT_CONNECTED
        except YouTubeError:
            return SAID_UNREACHABLE
        return [c for c in fresh if c.id not in skip][:MAX_BATCH]

    async def _hold(self, held: list[YouTubeComment]) -> None:
        try:
            await asyncio.to_thread(hold, self.held_file, held)
        except OSError:
            log.warning("Couldn't save the held comments")

    def _guide_state(self) -> tuple[slots.ShortsSettings, dict[str, str], set[tuple[str, str]]]:
        return slots.load(self.shorts_root), video_channels(self.shorts_root), guide_replied(self.guide_file)

    async def _guide_drafts(self, comments: list[YouTubeComment]) -> dict[str, Draft]:
        """{comment id: GUIDE draft} from the fixed template, no Claude call: one per viewer per video, and only
        for a channel with a guide link and the funnel on. The GUIDE comments left out get no draft."""
        if not comments:
            return {}
        settings, videos, seen = await asyncio.to_thread(self._guide_state)
        out = {}
        for c in comments:
            channel = videos.get(c.video_id)
            url = settings.guide(channel).link
            if url is None or (c.video_id, c.viewer) in seen:
                continue
            text = check_draft(guide_reply(url), url)
            if text is None:
                continue
            seen.add((c.video_id, c.viewer))
            out[c.id] = Draft(0, c.id, c.author, text, guide=channel, video_id=c.video_id, viewer=c.viewer)
        return out

    async def _guide_requests(self) -> AsyncIterator[str]:
        """ "Any guide requests?": only the GUIDE comments, drafted from the template. The count line names each
        draft's channel and the reply is fixed, so they count as heard; "send those replies" still asks."""
        if self.client is None:
            yield SAID_NOT_CONNECTED
            return
        yield SAID_CHECKING
        comments = await self._fetch()
        if isinstance(comments, str):
            yield comments
            return
        requests = [c for c in comments if presort(c) == GUIDE]
        found = await self._guide_drafts(requests)
        await self._hold([c for c in requests if c.id not in found])
        drafts = list(found.values())
        for n, draft in enumerate(drafts, 1):
            draft.n, draft.read = n, True
        if drafts:
            self.batch = Batch(uuid.uuid4().hex, drafts)
        log.info("YouTube comments: %d guide requests, %d drafts", len(requests), len(drafts))
        yield guides_line(drafts)
