"""Why ARVEX was slow: "why are you slow?", "what's slowing you down?", "show what's slow".

Reads the last replies' step times that arvex/slowness.py keeps in memory since start-up, says why the last
slow one was slow, and shows the "Why slow?" card beside the face: one line per recent reply with its time to
the first word and the reason. Answered here with no Claude call. For today's average against recent days,
see reply_speed ("how fast are you today?").
"""

from __future__ import annotations

import logging
import re

from . import Skill, SkillContext, strip_fillers

log = logging.getLogger(__name__)

CARD_ROWS = 8

SAID_NONE = "I haven't timed any replies since I started."
SAID_QUICK = "Nothing has been slow lately. My last reply took {total:.1f} seconds to my first word."
SAID_SLOW = "My last slow reply took {total:.1f} seconds. {reason}"
SAID_SHOWN = "Here's what's been slow."

_ASK = re.compile(r"why (?:are|were|was|is) (?:you|that|arvex|it|everything|things) (?:so |this |being )?slow"
                  r"(?: today| now)?"
                  r"|what(?:s| is| was) slowing (?:you|arvex|it|things|everything) down"
                  r"|what(?:s| is| was) making (?:you|arvex|it|things) (?:so )?slow"
                  r"|what made (?:you|that|it|arvex) (?:so )?slow")
_SHOW = re.compile(r"show (?:me )?(?:whats|what is|what was) (?:been )?slow|show (?:me )?(?:the )?why slow(?: card)?")
_EXTRA = ("can you", "could you", "tell me", "for me", "now", "please")


def _plain(text: str) -> str:
    return strip_fillers(text.replace("'", "").replace("’", ""), _EXTRA)


def card(replies: list) -> dict | None:
    """The keyword arguments for hub.send_list, or None with nothing timed yet."""
    if not replies:
        return None
    items = [{"text": f"{'Slow' if r.slow else 'OK'} {r.total:.1f} s: {r.reason}", "done": not r.slow}
             for r in replies[:CARD_ROWS]]
    return {"name": "Why slow?", "items": items}


class WhySlowSkill(Skill):
    name = "why_slow"

    def match(self, text: str) -> str | None:
        t = _plain(text)
        if _SHOW.fullmatch(t):
            return "show"
        if _ASK.fullmatch(t):
            return "ask"
        return None

    async def run(self, ctx: SkillContext, request: str) -> str:
        speed = getattr(ctx.assistant, "speed", None)
        # The question itself is a reply being timed: only earlier replies are answered about.
        replies = speed.recent() if speed is not None else []
        if not replies:
            return SAID_NONE
        shown = card(replies)
        if shown is not None and ctx.hub is not None:
            try:
                await ctx.hub.send_list(**shown)
            except Exception:  # a face problem must never spoil the spoken answer
                log.warning("Why slow card failed", exc_info=True)
        if request == "show":
            return SAID_SHOWN
        slow = speed.last_slow()
        if slow is None:
            return SAID_QUICK.format(total=replies[0].total)
        return SAID_SLOW.format(total=slow.total, reason=slow.reason)
