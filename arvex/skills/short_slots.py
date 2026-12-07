"""Shorts settings by voice (#1054): which voice speaks a Short, and when each channel's Shorts go public.

"use the Edge voice for Shorts" / "use your own voice for Shorts" pick the voiceover voice (one Edge take, or the
older own-voice order). "move Nova to one pm", "move Revo A to 10 am" change a channel's posting slot, in Melbourne
time; "when does Nova post?" says it. Both are kept in `shorts-settings.json` (`arvex/youtube/slots.py`), so they
survive a restart. No call to Claude. "move Nova B to 8 pm" moves a channel's daily Shorts slot (#1850), and while
daily Shorts are on for Nova, "when does Nova post?" names both daily times.

A slot only says *when* an approved Short goes public: uploading still needs "upload the Short" and a yes, and a
Short is always uploaded private with a publish time. This module sorts before `shorts.py`, so "when does Nova
post?" is answered here from the saved slot.

Split (#1753): `clock` and `parse_time` live in `_short_slots_time.py` and are re-exported here.
"""

from __future__ import annotations

import asyncio
import logging
import re
from pathlib import Path

from ..youtube import slots
from ..youtube.upload import last_revo_slot
from . import Skill, SkillContext, strip_fillers
from ._short_slots_time import _HOUR_WORDS, clock, parse_time
from .youtube_visuals import ROOT

log = logging.getLogger(__name__)

SAID_VOICE_EDGE = "Done, sir. Shorts get the Edge voice, in one take, from the next voiceover."
SAID_VOICE_OWN = "Done, sir. Shorts get my own voice from the next voiceover."
SAID_VOICE_ALREADY = "Shorts already use {voice}, sir."
SAID_VOICE_SAVE_FAILED = "I couldn't save that, sir. Shorts keep {voice}."
VOICE_NAMES = {"edge": "the Edge voice", "own": "my own voice"}

SAID_MOVED = "Done. {name} now posts at {clock}, Melbourne time, from the next Short."
SAID_MOVED_REVO = "Done. {what} {slot} is now {clock}, Melbourne time. Slot {other} stays at {other_clock}."
SAID_REVO_WHICH = ("Revo alternates two slots: A at {a} and B at {b}. Say move Revo A or move Revo B, then a time.")
SAID_SAME = "{name} already posts at {clock}, Melbourne time."
SAID_SAME_REVO = "{what} {slot} is already {clock}, Melbourne time."
SAID_AM_PM = "{hour} in the morning or the evening? Say move {name} to {word} am or {word} pm."
SAID_NO_TIME = "I didn't catch a time. Try move {name} to one pm."
SAID_UNKNOWN = "I run Nova, Byte and Revo."
SAID_SLOT_SAVE_FAILED = "I couldn't save that. {what} stays at {clock}."
SAID_POSTS = "{name} posts at {clock}, Melbourne time."
SAID_POSTS_DAILY = "{name} posts its daily Shorts at {a} and {b}, Melbourne time."
SAID_POSTS_REVO = "Revo alternates: slot A at {a}, slot B at {b}, Melbourne time. Next up is slot {next}."
SAID_CHANNELS = ("I run three, sir. Nova posts at {nova} and Byte at {byte}, Melbourne time. Revo is the A/B test: "
                 "slot A at {a}, slot B at {b}. Nothing goes up without your OK.")

# How speech to text spells the channel names, and Revo's A/B.
_ALIASES = {
    "nova": "nova", "nover": "nova", "novah": "nova",
    "byte": "byte", "bytes": "byte", "bite": "byte", "bites": "byte", "bight": "byte",
    "revo": "revo", "rivo": "revo", "reevo": "revo", "revoe": "revo", "reva": "revo", "rebo": "revo",
    "revvo": "revo",
}
_LETTERS = {"a": "A", "hey": "A", "eh": "A", "b": "B", "be": "B", "bee": "B"}

_SHORTS = r"(?:the )?(?:youtube )?shorts?"
_VOICE_EDGE = re.compile(rf"(?:use|switch to|pick) (?:the )?(?:edge|ryan|stock) voice for {_SHORTS}"
                         rf"|use ryan for {_SHORTS}|{_SHORTS} in (?:the )?edge voice")
_VOICE_OWN = re.compile(rf"(?:use|switch to|pick) your own voice for {_SHORTS}|{_SHORTS} in your own voice")
_MOVE = re.compile(r"(?:move|set|change) (?P<name>\w+)(?: (?P<letter>a|b|hey|eh|be|bee))?"
                   r"(?: (?P<what>channel|posts|slot|channels slot))? to (?P<time>.+)")
_WHEN = re.compile(r"(?:when|what time) does (?P<name>\w+) post")
_EXTRA = ("can you", "could you", "will you", "would you", "now")


_NAME_HEY = re.compile(r"\b(" + "|".join(_ALIASES) + r") hey\b")  # "move Revo hey" or "Nova hey": slot A


def _plain(text: str) -> str:
    t = _NAME_HEY.sub(r"\1 a", text.lower().replace("'", "").replace("’", ""))  # before "hey" goes as a filler
    return strip_fillers(t, _EXTRA)


def _channel(word: str) -> str | None:
    """The channel id a spoken name means: "nova", "bite", "novas" (from "Nova's"), else None."""
    return _ALIASES.get(word) or (_ALIASES.get(word[:-1]) if word.endswith("s") else None)


async def posts_line(root: Path, settings: slots.ShortsSettings, channel: str) -> str:
    """When `channel` posts, from the saved slots: the one answer for "when does Nova post?" (#1061)."""
    if channel != slots.REVO:
        return SAID_POSTS.format(name=slots.CHANNEL_NAMES[channel], clock=clock(settings.slot(channel)))
    last = await asyncio.to_thread(last_revo_slot, root)
    return SAID_POSTS_REVO.format(a=clock(settings.slot("revo:A")), b=clock(settings.slot("revo:B")),
                                  next="B" if last == "A" else "A")


def channels_line(settings: slots.ShortsSettings) -> str:
    """The answer to "which channels do you run?", with the saved slots, in the same words as `posts_line`."""
    return SAID_CHANNELS.format(nova=clock(settings.slot("nova")), byte=clock(settings.slot("byte")),
                                a=clock(settings.slot("revo:A")), b=clock(settings.slot("revo:B")))


class ShortSlotsSkill(Skill):
    name = "short_slots"

    def __init__(self, root: Path = ROOT) -> None:
        self.root = root  # the Shorts folder; the settings file sits next to it

    def match(self, text: str) -> tuple | None:
        t = _plain(text)
        if _VOICE_EDGE.fullmatch(t):
            return ("voice", "edge")
        if _VOICE_OWN.fullmatch(t):
            return ("voice", "own")
        found = _WHEN.fullmatch(t)
        if found:
            channel = _channel(found.group("name"))
            return ("when", channel) if channel else None  # other names are left to the Shorts skill
        found = _MOVE.fullmatch(t)
        if found:
            channel = _channel(found.group("name"))
            if channel is None:  # only "move Zed channel to ..." is about a channel; "move it to 3" is not
                return ("unknown",) if found.group("what") else None
            # a letter is Revo's A/B, or another channel's daily A/B (#1850)
            return ("move", channel, _LETTERS.get(found.group("letter") or ""), found.group("time"))
        return None

    async def run(self, ctx: SkillContext, request: tuple) -> str:
        kind = request[0]
        if kind == "unknown":
            return SAID_UNKNOWN
        settings = await asyncio.to_thread(slots.load, self.root)
        if kind == "voice":
            return await self._voice(settings, request[1])
        if kind == "when":
            return await self._when(ctx, settings, request[1])
        return await self._move(settings, request[1], request[2], request[3])

    async def _voice(self, settings: slots.ShortsSettings, voice: str) -> str:
        if settings.voice == voice:
            return SAID_VOICE_ALREADY.format(voice=VOICE_NAMES[voice])
        old, settings.voice = settings.voice, voice
        if not await self._save(settings):
            return SAID_VOICE_SAVE_FAILED.format(voice=VOICE_NAMES[old])
        return SAID_VOICE_EDGE if voice == "edge" else SAID_VOICE_OWN

    async def _when(self, ctx: SkillContext, settings: slots.ShortsSettings, channel: str) -> str:
        daily = next((s for s in getattr(ctx.assistant, "skills", None) or [] if s.name == "daily_shorts"), None)
        on = await daily.current() if daily is not None else None
        if on is not None and on.id == channel and channel != slots.REVO:  # Revo's line names its A/B already
            return SAID_POSTS_DAILY.format(name=on.name, a=clock(settings.slot(f"{channel}:A")),
                                           b=clock(settings.slot(f"{channel}:B")))
        return await posts_line(self.root, settings, channel)

    async def _move(self, settings: slots.ShortsSettings, channel: str, letter: str | None, said: str) -> str:
        name = slots.CHANNEL_NAMES[channel]
        if channel == slots.REVO and letter is None:
            return SAID_REVO_WHICH.format(a=clock(settings.slot("revo:A")), b=clock(settings.slot("revo:B")))
        named = f"{name} {letter}" if letter else name
        what = "Revo's slot" if channel == slots.REVO else f"{name}'s daily slot"
        at = parse_time(said)
        if at is None:
            return SAID_NO_TIME.format(name=named)
        if isinstance(at, int):
            word = _HOUR_WORDS[at]
            return SAID_AM_PM.format(hour=word.capitalize(), word=word, name=named)
        key = f"{channel}:{letter}" if letter else channel
        old = settings.slot(key)
        if at == old:
            if letter:
                return SAID_SAME_REVO.format(what=what, slot=letter, clock=clock(at))
            return SAID_SAME.format(name=name, clock=clock(at))
        settings.slots[key] = at
        if not await self._save(settings):
            return SAID_SLOT_SAVE_FAILED.format(what=f"{what} {letter}" if letter else name, clock=clock(old))
        if letter:
            other = "B" if letter == "A" else "A"
            return SAID_MOVED_REVO.format(what=what, slot=letter, clock=clock(at), other=other,
                                          other_clock=clock(settings.slot(f"{channel}:{other}")))
        return SAID_MOVED.format(name=name, clock=clock(at))

    async def _save(self, settings: slots.ShortsSettings) -> bool:
        try:
            await asyncio.to_thread(slots.save, self.root, settings)
        except OSError as exc:
            log.warning("Shorts settings weren't saved (%s)", type(exc).__name__)
            return False
        return True
