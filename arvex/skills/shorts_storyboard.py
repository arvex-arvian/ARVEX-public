"""A free storyboard for a Short, and Dilshan's OK on it (#1064): "storyboard a Byte Short about X", "read me the
storyboard", "approve the storyboard", "change shot 3 to ...".

It writes the script with the Short writer (`shorts.py`: the same one-off Claude call, channel, template and channel
rules), plus one Veo prompt per spoken line, in one call and at most the usual one fix pass. One version, never
options A to C. The stills are drawn locally and the phone gets one "Storyboard ready" push. No Chrome, no Flow,
no Veo and no credits: the OK is only saved (`youtube/storyboard.py`), for the clip step to check later.

The matcher runs before `youtube_options` (order 95), so "change short three to ..." (STT's "shot") is a shot
change here, not a change note there.

Split for #1747: the lines and matching helpers live in `_shorts_storyboard_text.py`, writing a new board in
`_shorts_storyboard_board.py`, and approve, read and change in `_shorts_storyboard_edit.py`. Every name that
moved is imported back here.
"""

from __future__ import annotations

import asyncio
import logging
from collections.abc import AsyncIterator
from typing import Any

from ..tools import Tier
from ..youtube import channels
from ..youtube.analytics import read_insights
from ..youtube.channels import Channel
from . import SkillContext
from . import youtube_stats as ys
from ._shorts_storyboard_board import _BoardMixin
from ._shorts_storyboard_edit import _EditMixin
from ._shorts_storyboard_text import (  # noqa: F401
    _APPROVE,
    _CHANGE,
    _EXTRA,
    _NO_TOPIC,
    _PLAIN_WORDS,
    _READ,
    _SHOT_NUMBERS,
    _WRITE,
    SB_ACK,
    SB_ACK_CHANNEL,
    SB_ALREADY,
    SB_APPROVED,
    SB_ASK_TOPIC,
    SB_ASK_TOPIC_CHANNEL,
    SB_CHANGE_ACK,
    SB_CHANGE_FAILED,
    SB_CHANGE_RULES,
    SB_CHANGED,
    SB_CHANGED_CLEARED,
    SB_CUT,
    SB_DRAWING,
    SB_NO_STILLS,
    SB_NO_SUCH_SHOT,
    SB_NONE,
    SB_NOT_HEARD,
    SB_OK_SAVE_FAILED,
    SB_RACED,
    SB_READ_APPROVED,
    SB_READ_SHOT,
    SB_READ_STALE,
    SB_READ_TAIL,
    SB_READ_WAITING,
    SB_READY,
    SB_READY_NO_PUSH,
    SB_UNKNOWN_CHANNEL,
    SB_WORKING,
    SB_WORKING_LOOPED,
    SB_WORKING_PLAIN,
    SHORTS_STORYBOARD,
    SHORTS_STORYBOARD_SHOT,
    WORKING_DAYS,
    WORKING_TITLE_WORDS,
    Request,
    _plain,
    _sentence,
    _shot_number,
)
from .shorts import MAX_TOPIC_WORDS, ShortsSkill

log = logging.getLogger(__name__)


class StoryboardSkill(_BoardMixin, _EditMixin, ShortsSkill):
    """The Short writer's Claude call, templates and folders, with the storyboard's own commands."""

    name = "shorts_storyboard"
    order = 95  # before youtube_options (100), whose "change the Short ..." would file "3 to ..." as a note
    run_timeout = None

    def __init__(self, *args: Any, **kwargs: Any) -> None:
        super().__init__(*args, **kwargs)
        # Short folder name -> the fingerprint of the board Dilshan last heard about ("storyboard ready", "read me",
        # a change). The voice OK is for that board, so a change he hasn't heard can't be approved unheard.
        self._heard: dict[str, str] = {}
        self.insights_file = ys.INSIGHTS_FILE

    def tier_for(self, request: Request) -> Tier:
        return Tier.CONFIRM if request[0] == "approve" else Tier.SAFE  # the OK is what the clip step will trust

    def match(self, text: str) -> Request | None:
        t = _plain(text)
        if found := _WRITE.fullmatch(t):
            topic, word = found.group("topic"), found.group("channel")
            if not 1 <= len(topic.split()) <= MAX_TOPIC_WORDS:
                return None
            if word is None or word in _PLAIN_WORDS:
                return ("write", None, topic)
            channel = channels.find(word)
            return ("write", channel.id, topic) if channel else ("unknown",)
        if found := _NO_TOPIC.fullmatch(t):
            word = found.group("channel")
            if word is None or word in _PLAIN_WORDS:
                return ("ask_topic", None)
            channel = channels.find(word)
            return ("ask_topic", channel.id) if channel else ("unknown",)
        if _APPROVE.fullmatch(t):
            return ("approve",)
        if _READ.fullmatch(t):
            return ("read",)
        if found := _CHANGE.fullmatch(t):
            n = _shot_number(found.group("n"))
            return ("change", n, found.group("text")) if n is not None else None
        return None

    async def run(self, ctx: SkillContext, request: Request) -> AsyncIterator[str] | str:
        kind = request[0]
        if kind == "unknown":
            return SB_UNKNOWN_CHANNEL
        if kind == "ask_topic":
            return await self._ask_topic(request[1])
        if kind == "approve":
            return await asyncio.to_thread(self._approve)
        if kind == "read":
            return self._read_pieces()
        if kind == "change":
            return self._change(ctx, request[1], request[2])
        return self._storyboard(ctx, request[1], request[2])

    # --- "storyboard a Short" with no topic (#1118) ---

    def working_line(self, channel: Channel | None) -> str:
        """One line on this week's best Short from the local insights file, or "" (no file, too old, another channel,
        nothing watched). No network call."""
        insights = read_insights(self.insights_file)
        if insights is None or (ys.today() - insights.generated).days > WORKING_DAYS:
            return ""
        if channel and (not insights.channel_id or channels.youtube_id(channel) != insights.channel_id):
            return ""
        best = next((s for s in insights.best if s.views > 0), None)
        title = ys.clean_title(best.title, WORKING_TITLE_WORDS).replace('"', "") if best else ""
        if best is None or not title:
            return ""
        owner = next((c for c in channels.CHANNELS if channels.youtube_id(c) == insights.channel_id), None)
        whose = f"{owner.name}'s" if owner and insights.channel_id else "Your"
        if best.avg_view_percent >= 100:
            return SB_WORKING_LOOPED.format(whose=whose, title=title)
        pct = min(round(best.avg_view_percent), 99)  # 99.6 wasn't watched right through
        if pct <= 0:
            return SB_WORKING_PLAIN.format(whose=whose, title=title)
        return SB_WORKING.format(whose=whose, title=title, pct=pct)

    async def _ask_topic(self, channel_id: str | None) -> str:
        channel = channels.by_id(channel_id)
        line = await asyncio.to_thread(self.working_line, channel)
        ask = SB_ASK_TOPIC_CHANNEL.format(name=channel.name) if channel else SB_ASK_TOPIC
        return f"{line} {ask}" if line else ask
