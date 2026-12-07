"""Legiit by voice (#1083): "which Legiit service is next?" and "Legiit service C is live".

Dilshan publishes one of the 7 Legiit services a day from `legiit-kit.md` and tells ARVEX when one is live; ARVEX
keeps the list in `data/earning/legiit.json` (`arvex/freelance/legiit.py`) and names the next one. ARVEX never signs
in to Legiit or publishes anything. No call to Claude.
"""

from __future__ import annotations

import asyncio
import logging
import re
from pathlib import Path

from ..freelance import legiit
from . import Skill, SkillContext, strip_fillers

log = logging.getLogger(__name__)

SAID_NEXT = "Next on Legiit is service {letter}, {name}: day {day} of 7. The texts are in legiit-kit.md."
SAID_ALL_LIVE = "All 7 Legiit services are live, sir. Nothing left to publish."
SAID_MARKED = "Noted: Legiit service {letter} is live."
SAID_ALREADY = "Legiit service {letter} is already marked live."
SAID_UNMARKED = "Okay, Legiit service {letter} is no longer marked live."
SAID_NOT_MARKED = "Legiit service {letter} wasn't marked live."
SAID_SAVE_FAILED = "I couldn't save that, sir, so Legiit service {letter} stays as it was."
SAID_UNKNOWN = "Legiit services go from A to G."

# How speech to text spells Legiit, and the service letters.
_LEGIIT = r"(?:legiit|legit|ledgit|legitt|leggit)"
_LETTERS = {"a": "A", "b": "B", "be": "B", "bee": "B", "c": "C", "see": "C", "sea": "C", "d": "D", "dee": "D",
            "e": "E", "f": "F", "eff": "F", "g": "G", "gee": "G"}
_NEXT = re.compile(rf"(?:which|what) {_LEGIIT} service (?:is |s )?(?:next|up next)"
                   rf"|(?:which|what) service (?:is |s )?next on {_LEGIIT}"
                   rf"|(?:what s|whats|what is) next on {_LEGIIT}"
                   rf"|(?:the )?next {_LEGIIT} service")
_LIVE = re.compile(rf"{_LEGIIT} service (?P<letter>\w+) (?:is|s) (?:live|published|up)"
                   rf"|(?:mark|set) {_LEGIIT} service (?P<letter2>\w+) (?:as )?(?:live|published)")
_NOT_LIVE = re.compile(rf"{_LEGIIT} service (?P<letter>\w+) (?:is not|isn t|isnt) (?:live|published|up)")
_EXTRA = ("can you", "could you", "tell me", "now")


def _plain(text: str) -> str:
    return strip_fillers(text, _EXTRA)


def next_line(live: set[str]) -> str:
    service = legiit.next_service(live)
    if service is None:
        return SAID_ALL_LIVE
    return SAID_NEXT.format(letter=service.letter, name=service.name, day=service.day)


class LegiitSkill(Skill):
    name = "legiit"

    def __init__(self, path: Path = legiit.DEFAULT_PATH) -> None:
        self.path = path

    def match(self, text: str) -> tuple | None:
        t = _plain(text)
        if _NEXT.fullmatch(t):
            return ("next",)
        for kind, pattern in (("live", _LIVE), ("not_live", _NOT_LIVE)):
            found = pattern.fullmatch(t)
            if found:
                word = found.group("letter") or found.groupdict().get("letter2")
                letter = _LETTERS.get(word or "")
                return (kind, letter) if letter else ("unknown",)
        return None

    async def run(self, ctx: SkillContext, request: tuple) -> str:
        kind = request[0]
        if kind == "unknown":
            return SAID_UNKNOWN
        live = await asyncio.to_thread(legiit.load, self.path)
        if kind == "next":
            return next_line(live)
        letter = request[1]
        if kind == "live":
            if letter in live:
                return f"{SAID_ALREADY.format(letter=letter)} {next_line(live)}"
            changed = live | {letter}
        else:
            if letter not in live:
                return SAID_NOT_MARKED.format(letter=letter)
            changed = live - {letter}
        try:
            await asyncio.to_thread(legiit.save, changed, self.path)
        except OSError as exc:
            log.warning("The Legiit list wasn't saved (%s)", type(exc).__name__)
            return SAID_SAVE_FAILED.format(letter=letter)
        if kind == "live":
            return f"{SAID_MARKED.format(letter=letter)} {next_line(changed)}"
        return SAID_UNMARKED.format(letter=letter)
