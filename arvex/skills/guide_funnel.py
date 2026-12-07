"""The "comment GUIDE" funnel by voice (#1123): "turn the guide comment off for Byte", "what's Nova's guide link?".

The switch is kept per channel in `shorts-settings.json` (`arvex/youtube/slots.py`), so it survives a restart, and
it changes the pinned comment of the next Shorts (`arvex/youtube/guide.py`). The link itself is only ever set in
that file: ARVEX never reads it aloud, it only says whether it is set. No call to Claude. "Any guide requests?"
lives with the other comment commands in `youtube_comments.py`.
"""

from __future__ import annotations

import asyncio
import logging
import re
from dataclasses import replace
from pathlib import Path

from ..youtube import channels, slots
from . import Skill, SkillContext, strip_fillers
from .youtube_visuals import ROOT

log = logging.getLogger(__name__)

SAID_ON = "Done, sir. {name}'s pinned comment offers the guide from the next Short."
SAID_OFF = "Done, sir. {name}'s pinned comment leaves the guide out from the next Short."
SAID_ALREADY = "{name}'s guide comment is already {state}, sir."
SAID_NO_LINK = "{name} has no guide link yet, sir. Add it in the Shorts settings."
SAID_SAVE_FAILED = "I couldn't save that, sir. {name}'s guide comment stays {state}."
SAID_UNKNOWN = "I run Nova, Byte and Revo."
SAID_SET = "{name}'s guide is set."
SAID_SET_OFF = "{name}'s guide is set, but its guide comment is off."
SAID_NOT_SET = "{name}'s guide is not set. Add the link in the Shorts settings."

_GUIDE = r"(?:the )?guide(?: comments?| funnel)?"
_SWITCH = re.compile(rf"(?:turn|switch|set) {_GUIDE} (?P<state>on|off) for (?P<name>\w+)"
                     rf"|(?:turn|switch|set) {_GUIDE} for (?P<name2>\w+) (?P<state2>on|off)"
                     rf"|(?:turn|switch|set) (?P<name3>\w+?)s? {_GUIDE} (?P<state3>on|off)")
_LINK = re.compile(r"(?:whats|what is|is) (?P<name>\w+?)s? guide(?: link)?(?: set)?")
_EXTRA = ("can you", "could you", "will you", "would you", "now")


def _plain(text: str) -> str:
    return strip_fillers(text.lower().replace("'", "").replace("’", ""), _EXTRA)


def _channel(word: str) -> channels.Channel | None:
    """The channel a spoken name means, also with an "s" from "Nova's" left on."""
    return channels.find(word) or (channels.find(word[:-1]) if word.endswith("s") else None)


class GuideFunnelSkill(Skill):
    name = "guide_funnel"

    def __init__(self, root: Path = ROOT) -> None:
        self.root = root  # the Shorts folder; the settings file sits next to it

    def match(self, text: str) -> tuple | None:
        t = _plain(text)
        found = _SWITCH.fullmatch(t)
        if found:
            name = found.group("name") or found.group("name2") or found.group("name3")
            state = found.group("state") or found.group("state2") or found.group("state3")
            channel = _channel(name)
            return ("switch", channel.id, state == "on") if channel else ("unknown",)
        found = _LINK.fullmatch(t)
        if found:
            channel = _channel(found.group("name"))
            if channel:
                return ("link", channel.id)
            return ("unknown",) if "guide link" in t else None  # "what's the guide?" is left to Claude
        return None

    async def run(self, ctx: SkillContext, request: tuple) -> str:
        if request[0] == "unknown":
            return SAID_UNKNOWN
        settings = await asyncio.to_thread(slots.load, self.root)
        channel = request[1]
        name = slots.CHANNEL_NAMES[channel]
        guide = settings.guide(channel)
        if request[0] == "link":
            if not guide.url:
                return SAID_NOT_SET.format(name=name)
            return SAID_SET.format(name=name) if guide.on else SAID_SET_OFF.format(name=name)
        on = request[2]
        if guide.on == on:
            if on and not guide.url:
                return SAID_NO_LINK.format(name=name)
            return SAID_ALREADY.format(name=name, state="on" if on else "off")
        settings.guides[channel] = replace(guide, on=on)
        try:
            await asyncio.to_thread(slots.save, self.root, settings)
        except OSError as exc:
            log.warning("Shorts settings weren't saved (%s)", type(exc).__name__)
            return SAID_SAVE_FAILED.format(name=name, state="on" if guide.on else "off")
        if on and not guide.url:
            return SAID_NO_LINK.format(name=name)  # on, but nothing is offered until the link is there
        return SAID_ON.format(name=name) if on else SAID_OFF.format(name=name)
