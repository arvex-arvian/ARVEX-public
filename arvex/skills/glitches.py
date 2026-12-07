"""Today's glitches (#921): "any glitches today?", "any bugs today?", "did anything go wrong today?".

Read from `data/glitches.jsonl`, which arvex/glitches.py writes while ARVEX runs. Answered here with no Claude
call. Only plain names per kind are spoken, never a log line, a logger name or what was said. The full list is
on the `/bugs` page of the local server.
"""

from __future__ import annotations

import asyncio
import logging
import re
from collections.abc import Callable
from datetime import datetime, timedelta

from .. import glitches
from ..schedule import spoken_time
from . import Skill, SkillContext, strip_fillers

log = logging.getLogger(__name__)

SAID_NONE = "No glitches today."
SAID_ONE = "One today: {a}."
SAID_TWO = "Two today: {a}, and {b}."
SAID_MANY = "{count} today. The latest: {a}, and before that {b}. The rest are on the bugs page."
SAID_SAME = "{count} today, all {plural}. The latest {time}."
SAID_FLOOD = "Over {limit} today, so I stopped writing them down."
SAID_UNREADABLE = "I couldn't read my glitch list."
SAID_OFF = "I'm not watching for glitches at the moment."
SAID_FAILED = "I stopped watching at {time}, so the list may be short."
JUST_NOW = timedelta(minutes=2)

_COUNTS = ("No", "One", "Two", "Three", "Four", "Five", "Six", "Seven", "Eight", "Nine", "Ten")
_HAD = r"(?:were there |have there been |did you have |have you had )?"
_ASK = re.compile(_HAD + r"any glitches(?: today)?"
                  + r"|" + _HAD + r"any (?:bugs|errors) today"
                  + r"|how many glitches(?: have you had| did you have)?(?: today)?"
                  + r"|what glitches (?:did you have|have you had)(?: today)?"
                  + r"|glitch report"
                  + r"|did anything (?:go wrong|break) today")
_EXTRA = ("can you", "could you", "tell me", "so far")

_AREAS = (("tts", " in my voice"), ("voices", " in my voice"), ("stt", " in my hearing"),
          ("wake", " in my hearing"), ("audio", " in my hearing"), ("echo", " in my hearing"),
          ("brain", " in my thinking"), ("providers", " in my thinking"), ("phone", " in the phone link"),
          ("server", " in the face link"), ("hub", " in the face link"))
_PLURALS = {"no_reply": "unanswered questions", "repeat_did_you_mean": "double checks on what you meant",
            "self_barge_in": "times I may have heard myself", "face_closed": "face closes",
            "phone_dropped": "phone drops", "recorder_stopped": "losses of the PC's sound",
            "slow_turn": "slow replies", "error": "errors", "warning": "warnings"}
_NO_REPLY = {"corrected": "no reply after you corrected me", "barge_in": "no reply after you cut in"}
_NAMES = {"repeat_did_you_mean": "asking what you meant twice", "self_barge_in": "I may have heard my own voice",
          "face_closed": "the face closed on its own", "phone_dropped": "the phone dropped",
          "recorder_stopped": "I lost the PC's sound"}


def _plain(text: str) -> str:
    return strip_fillers(text.replace("'", "").replace("’", ""), _EXTRA)


def area(logger: object) -> str:
    """" in my voice" for a voice module's logger, "" for one with no plain name."""
    parts = str(logger).split(".")
    if parts[:1] == ["arvex"]:
        parts = parts[1:]
    if len(parts) >= 2 and parts[0] == "skills":
        return f" in the {parts[1].replace('_', ' ')} skill"
    for module, words in _AREAS:
        if parts[:1] == [module]:
            return words
    return ""


def name(g: glitches.Glitch) -> str:
    """The plain spoken name of one glitch, from its kind and only the numbers in its detail."""
    d = g.detail
    if g.kind == "no_reply":
        return _NO_REPLY.get(d.get("after"), "no reply to a question")
    if g.kind == "slow_turn":
        if d.get("slow") == "text":
            return f"slow speech to text, {round(float(d.get('text_s') or 0))} seconds"
        return f"a slow reply, {round(float(d.get('voice_s') or 0))} seconds to my first word"
    if g.kind in ("error", "warning"):
        return f"{'an error' if g.kind == 'error' else 'a warning'}{area(d.get('logger', ''))}"
    return _NAMES.get(g.kind, "a glitch")


def when(g: glitches.Glitch, now: datetime) -> str:
    at = glitches.parse_at(g.at)
    if at is None:
        return ""
    now = now if now.tzinfo is not None else now.astimezone()
    if now - at < JUST_NOW:
        return "just now"
    return f"at {spoken_time(at.astimezone(now.tzinfo))}"


def count_word(n: int) -> str:
    return _COUNTS[n] if n < len(_COUNTS) else str(n)


def answer(rows: list[glitches.Glitch], now: datetime, failed_at: datetime | None = None) -> str:
    """What ARVEX says for today's glitches, newest first."""
    flood = next((g for g in rows if g.kind == glitches.FLOOD), None)
    found = [g for g in rows if g.kind != glitches.FLOOD]

    def item(g: glitches.Glitch) -> str:
        return f"{name(g)}, {when(g, now)}"

    if not found:
        said = SAID_NONE
    elif len(found) == 1:
        said = SAID_ONE.format(a=item(found[0]))
    elif len(found) == 2:
        said = SAID_TWO.format(a=item(found[0]), b=item(found[1]))
    elif flood is None and len({g.kind for g in found}) == 1:
        said = SAID_SAME.format(count=count_word(len(found)), plural=_PLURALS.get(found[0].kind, "glitches"),
                                time=when(found[0], now))
    else:
        said = SAID_MANY.format(count=count_word(len(found)), a=item(found[0]), b=item(found[1]))
    if flood is not None:
        limit = flood.detail.get("limit", glitches.DAY_LINES)
        latest = f" The latest: {item(found[0])}, and before that {item(found[1])}." if len(found) >= 2 else ""
        said = SAID_FLOOD.format(limit=limit) + latest
    if failed_at is not None and failed_at.date() == now.date():
        said += " " + SAID_FAILED.format(time=spoken_time(failed_at))
    return said


class GlitchesSkill(Skill):
    name = "glitches"

    def __init__(self, clock: Callable[[], datetime] = glitches._now) -> None:
        self.clock = clock

    def match(self, text: str) -> str | None:
        return "today" if _ASK.fullmatch(_plain(text)) else None

    async def run(self, ctx: SkillContext, request: str) -> str:
        watcher = glitches.current()
        if watcher is None:
            return SAID_OFF
        now = self.clock()
        try:
            rows = await asyncio.to_thread(watcher.log.day, now.date())
        except Exception as exc:  # a locked or broken file: say so, never "no glitches"
            log.warning("Couldn't read the glitch list (%s)", type(exc).__name__)
            return SAID_UNREADABLE
        return answer(rows, now, watcher.failed_at)
