"""YouTube comments by voice (#849): "any new comments?", "read the rest", "skip reply 3", "send those replies".

The comments are sorted into question, praise, spam and rude: links are spam in code, the rest in one Claude call
with a forced output tool. Only questions and praise get a draft, and every draft is checked in code. Nothing is
posted until "send those replies" gets a CONFIRM tier spoken yes (and the voice lock). The batch lives only in
memory and is replaced by the next check, so an old draft can never be sent later. Spam and rude comments are
never read aloud; they are kept in `data/youtube/held.json`. Off with ARVEX_YOUTUBE_COMMENTS=0.

GUIDE comments (#1123) never go to Claude: each gets the fixed reply with its channel's guide link (the channel
comes from `uploaded.jsonl`), at most one per viewer per video (`data/youtube/guide-replied.json` keeps who already
got one). With no link for the channel, or a repeat, the comment is held with no draft. "Any guide requests?"
drafts only those, and they are sent by the same "send those replies" yes.

This module keeps the skill class; its words, drafts, guide replies and check live in the `_youtube_comments_*`
modules next to it (#1747), and every name that moved is imported back here.
"""

from __future__ import annotations

import asyncio
import logging
from collections.abc import AsyncIterator
from pathlib import Path

from ..tools import Tier
from ..youtube.analytics import YouTubeError
from ..youtube.comments import YouTubeComments, make_client, remember_guide
from . import Skill, SkillContext, env_bool
from ._youtube_comments_check import _CheckMixin
from ._youtube_comments_guides import _GuidesMixin
from ._youtube_comments_lines import (  # noqa: F401
    Batch,
    Draft,
    PostRepliesTool,
    _and,
    _pieces,
    counts_line,
    guides_line,
    numbers_line,
)
from ._youtube_comments_words import (  # noqa: F401
    _CHECK,
    _FILLER,
    _GUIDES,
    _NUM,
    _NUM_WORDS,
    _REST,
    _SEND,
    _SKIP,
    DRAFT_SYSTEM,
    GUIDE_FILE,
    HELD_FILE,
    READ_AT_ONCE,
    SAID_CHECKING,
    SAID_DRAFTS,
    SAID_END,
    SAID_NO_GUIDES,
    SAID_NO_POLICY,
    SAID_NONE_NEW,
    SAID_NOT_CONNECTED,
    SAID_NOT_HEARD,
    SAID_NOTHING_TO_SEND,
    SAID_PAUSED,
    SAID_SORT_FAILED,
    SAID_STALE,
    SAID_UNREACHABLE,
    SORT_MAX_TOKENS,
    SORT_TIMEOUT,
    SORT_TOOL,
    _plain,
)
from .pc import say_number
from .youtube_visuals import ROOT

log = logging.getLogger(__name__)


class YoutubeCommentsSkill(_CheckMixin, _GuidesMixin, Skill):
    name = "youtube_comments"
    needs_speaker = True  # "send those replies" goes through the voice lock
    run_timeout = 60.0  # sending waits for the spoken yes and posts one reply at a time

    def __init__(self) -> None:
        self.client: YouTubeComments | None = None
        self.held_file: Path = HELD_FILE
        self.guide_file: Path = GUIDE_FILE
        self.shorts_root: Path = ROOT  # its `uploaded.jsonl` says which channel a video is on
        self.batch: Batch | None = None
        self._lock = asyncio.Lock()

    def setup(self, ctx: SkillContext) -> bool:
        if not env_bool("ARVEX_YOUTUBE_COMMENTS", True):
            return False
        self.client = make_client(ctx.settings)
        return True

    def tier_for(self, request) -> Tier:
        return Tier.CONFIRM if request[0] == "send" else Tier.SAFE

    def match(self, text: str):
        t = _plain(text)
        if _CHECK.fullmatch(t):
            return ("check", 0)
        if _GUIDES.fullmatch(t):
            return ("guides", 0)
        if _SKIP.fullmatch(t):
            word = _SKIP.fullmatch(t).group(1)
            return ("skip", int(word) if word.isdigit() else _NUM_WORDS[word])
        if _SEND.fullmatch(t):
            return ("send", 0)
        if _REST.fullmatch(t) and self.batch is not None and self.batch.unread():
            return ("rest", 0)
        return None

    async def run(self, ctx: SkillContext, request) -> str | AsyncIterator[str]:
        action, n = request
        if action == "check":
            return self._check(ctx)
        if action == "guides":
            return self._guide_requests()
        if action == "rest":
            return _pieces(self._read_drafts())
        if action == "skip":
            return self._skip(n)
        return await self._send(ctx)

    # --- skip and send -------------------------------------------------------------------------------------

    def _skip(self, n: int) -> str:
        batch = self.batch
        draft = next((d for d in batch.drafts if d.n == n), None) if batch else None
        if draft is None:
            return f"There's no reply {say_number(n)}."
        if draft.sent:
            return f"Reply {say_number(n)} has already been posted."
        batch.drafts.remove(draft)
        left = len(batch.left())
        tail = "That was the last one." if not left else f"{say_number(left).capitalize()} left."
        return f"Reply {say_number(n)} dropped. {tail}"

    async def _send(self, ctx: SkillContext) -> str:
        async with self._lock:
            batch = self.batch
            todo = batch.heard() if batch else []
            if not todo or self.client is None:
                return SAID_NOT_HEARD if batch and batch.left() else SAID_NOTHING_TO_SEND
            brain = getattr(ctx.assistant, "brain", None)
            policy = getattr(brain, "policy", None)
            if policy is None:  # no way to ask: post nothing rather than post unchecked
                return SAID_NO_POLICY
            pause = getattr(brain, "pause", None)
            if pause is not None and pause.paused:
                return SAID_PAUSED
            if not await policy.authorize(PostRepliesTool(), {"count": len(todo)}, brain.confirm,
                                          speaker=ctx.speaker):
                return ""  # the confirmer has already said why nothing was sent
            if self.batch is None or self.batch.id != batch.id:
                return SAID_STALE
            failed: list[Draft] = []
            for draft in todo:
                if draft.sent:
                    continue
                try:
                    await self.client.post_reply(draft.parent_id, draft.text)
                except YouTubeError:
                    failed.append(draft)
                    continue
                draft.sent = True  # marked at once, so a retry never posts it twice
            guided = [(d.video_id, d.viewer) for d in todo if d.sent and d.guide]
            try:
                await asyncio.to_thread(remember_guide, self.guide_file, guided)
            except OSError:
                log.warning("Couldn't save who got a guide reply")
            posted = len(todo) - len(failed)
            log.info("YouTube replies: %d posted, %d failed", posted, len(failed))
            unheard = len([d for d in batch.left() if not d.read])
            tail = "" if not unheard else (
                f" {say_number(unheard).capitalize()} you haven't heard {'is' if unheard == 1 else 'are'} still "
                "waiting. Say 'read the rest' first.")
            if not failed:
                return (f"Done. {say_number(posted).capitalize()} {'reply' if posted == 1 else 'replies'} "
                        f"posted.{tail}")
            if not posted:
                return (f"None of them went through, so all {say_number(len(failed))} are still waiting."
                        if len(failed) > 1 else "It didn't go through, so it's still waiting.") + tail
            pronoun = "it's" if len(failed) == 1 else "they're"
            return f"Posted {say_number(posted)}. {numbers_line(failed)} failed, so {pronoun} still waiting.{tail}"
