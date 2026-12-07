"""The call skill (#1359, step 2 of #1341): "call the Bistro to book a table" finds the contact and the goal.

Nothing is dialled yet. The only place a number can come from is data/contacts.toml, through
`ContactBook.find(who, CALL)`; with no single match ARVEX asks or says why, and never guesses one.
The number stays inside arvex/contacts.py: it is never spoken, logged or given to Claude.

A "call Mum" asked through the Siri Shortcut is left to the phone_action tool (#121), which rings it on the iPhone.
"""

from __future__ import annotations

import asyncio
import re
from dataclasses import dataclass
from pathlib import Path

from ..contacts import CALL, ContactBook, norm
from . import _NAMES, Skill, SkillContext

NOT_SET_UP = "Calling isn't set up yet, so please dial them yourself."
ONLY_CONTACTS = "I can only call people in your contacts for now."
EMERGENCY = "Please dial {n} yourself, straight away."
MAX_WHO_WORDS = 5
MAX_GOAL_CHARS = 200
MIN_NUMBER_DIGITS = 5  # "Studio 54" is a name; "07700 900123" is a number
EMERGENCY_NUMBERS = {"999", "911", "112"}

_LEAD = "|".join(sorted({*_NAMES, "hey", "ok", "okay", "please", "can you", "could you", "would you", "will you"},
                        key=len, reverse=True))
# Words after the name that say how, not who: "call Mum back", "ring Sam on FaceTime".
_TAIL = r"(?:\s+(?:back|again|now|right now|please|for me|quickly|on (?:facetime|speaker|whatsapp|the phone)))*"
_COMMAND = re.compile(rf"^(?:(?:{_LEAD})\s+)*(?P<verb>call|ring|phone)\s+(?:up\s+)?(?P<who>.+?){_TAIL}"
                      rf"(?:\s+(?P<link>to|and|about)\s+(?P<goal>.+?))?{_TAIL}$", re.IGNORECASE)
# "call Mum tomorrow", "ring Sam at 5": a call for later is a reminder, so the usual handlers take it.
_LATER = re.compile(r"\s(?:later|tomorrow|tonight|today|soon|this \w+|next \w+|in (?:a few|a|an|\w+) \w+"
                    r"|at \d.*|on (?:mon|tues|wednes|thurs|fri|satur|sun)day)$", re.IGNORECASE)
# "call me Tony", "call it a day", "phone number": not a person to call.
_NOT_WHO = {"me", "it", "this", "that", "you", "him", "her", "them", "us", "off", "back", "a", "an", "time",
            "number", "pairing", "alerts", "alert", "notifications", "home", "anyone", "someone", "somebody"}
# "Phone Link isn't working", "phone battery low": the noun, not the verb.
_PHONE_NOUNS = {"link", "battery", "screen", "case", "charger", "charging", "calls", "settings", "app", "bill",
                "is", "isn't", "won't", "keeps", "died", "dead", "signal", "storage", "camera", "update"}
_DETERMINERS = ("the ", "my ")


@dataclass(frozen=True)
class CallRequest:
    """Who to call and why, for the call script (step 3). The number is not here: it stays in contacts."""

    contact_name: str
    goal: str = ""  # reads after the name: "to book a table for three at 7pm", "about Friday", or ""


@dataclass(frozen=True)
class Asked:
    """What was said: the name as heard and the goal phrase."""

    who: str
    goal: str = ""


def _clean(text: str) -> str:
    t = text.replace("’", "'")
    t = re.sub(r"[,!?;\"]", " ", t)
    return " ".join(t.split()).strip(" .")


def parse(text: str) -> Asked | None:
    """The person and goal in "call X", "ring X to Y", "phone X about Y", or None if it isn't a call command."""
    found = _COMMAND.match(_clean(text))
    if found is None:
        return None
    who = found["who"].strip(" .")
    words = who.split()
    if not words or words[0].lower() in _NOT_WHO or len(words) > MAX_WHO_WORDS or _LATER.search(who):
        return None
    if found["verb"].lower() == "phone" and words[0].lower() in _PHONE_NOUNS:
        return None
    goal = ""
    if found["goal"]:
        link = "about" if found["link"].lower() == "about" else "to"
        goal = f"{link} {_shorten(found['goal'].strip(' .'))}"
    return Asked(who, goal)


def _shorten(goal: str) -> str:
    """At most MAX_GOAL_CHARS, cut at a space so step 3 never speaks half a word."""
    if len(goal) <= MAX_GOAL_CHARS:
        return goal
    head = goal[:MAX_GOAL_CHARS + 1]
    return head.rsplit(" ", 1)[0] if " " in head else goal[:MAX_GOAL_CHARS]


class PhoneCallSkill(Skill):
    name = "phone_call"

    def __init__(self, path: Path | None = None) -> None:
        self.book = ContactBook(path)
        self._ctx: SkillContext | None = None
        self.last_request: CallRequest | None = None  # what step 3 (script and confirm) will pick up

    def setup(self, ctx: SkillContext) -> bool:
        self._ctx = ctx
        return True

    def _shortcut_turn(self) -> bool:
        """A Siri Shortcut turn: its calls go to the iPhone through the phone_action tool instead."""
        ctx = self._ctx
        hub = getattr(ctx, "hub", None)
        turns = getattr(hub, "turns", None)
        turn = getattr(getattr(ctx, "assistant", None), "current_turn", "")
        return turns is not None and turns.is_open(turn)

    def match(self, text: str) -> Asked | None:
        asked = parse(text)
        if asked is None or self._shortcut_turn():
            return None
        return asked

    def _key(self, who: str) -> str:
        """The name as said when a contact has it ("The Bistro"), else without a leading "the" or "my"."""
        keys = {k for c in self.book.contacts for k in c.keys()}
        bare = who
        while bare.lower().startswith(_DETERMINERS):
            bare = bare.split(" ", 1)[1]
        return who if norm(who) in keys or not bare else bare

    async def lookup(self, asked: Asked) -> CallRequest | str:
        """The checked contact and goal, or the sentence ARVEX says instead (not found, which one, no number)."""
        if asked.who in EMERGENCY_NUMBERS:  # never "I don't have a 999 in your contacts"
            return EMERGENCY.format(n=asked.who)
        if sum(c.isdigit() for c in asked.who) >= MIN_NUMBER_DIGITS:  # a said number waits for the confirm (step 3)
            return ONLY_CONTACTS
        await asyncio.to_thread(self.book.load)  # read each time, so an edited file counts at once
        found = self.book.find(self._key(asked.who), CALL)
        if found.contact is None:
            return found.said
        return CallRequest(found.contact.name, asked.goal)

    async def run(self, ctx: SkillContext, request: Asked) -> str:
        result = await self.lookup(request)
        if isinstance(result, str):
            self.last_request = None
            return result
        self.last_request = result
        head = f"{result.contact_name}, {result.goal}" if result.goal else result.contact_name
        return f"{head}. {NOT_SET_UP}"
