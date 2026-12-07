"""Saved meeting notes: the phrases, the limits and the parsed request. Split from meeting_notes.py (#1748)."""

from __future__ import annotations

import re
from dataclasses import dataclass

SPOKEN_COMMITMENTS = 3
_WEEKDAYS = ("monday", "tuesday", "wednesday", "thursday", "friday", "saturday", "sunday")
_DAY = r"(?:today|yesterday|this morning|" + "|".join(_WEEKDAYS) + ")"
_DAYS = r"(?:today|yesterday|" + "|".join(_WEEKDAYS) + r")s?"  # "todays" is "today's" without its apostrophe
_NAME = r"[a-z0-9]+(?: [a-z0-9]+){0,3}"
_LATEST = frozenset({"meeting", "last meeting", "latest meeting", "last", "latest"})
_NOT_A_NAME = frozenset({"my", "the", "your", "our", "these", "those", "this", "that"})
_READ = (
    re.compile(rf"read (?:me )?(?:my|the) (?P<ref>{_NAME}) notes"),
    re.compile(rf"read (?:me )?(?:(?:my|the) )?notes from (?:on )?(?P<ref>{_NAME})"),
    re.compile(rf"read (?:me )?(?P<ref>{_DAYS}) notes"),
)
_COMMITMENTS = re.compile(
    rf"what did i (?:(?:say|said) (?:id|i would|i will|ill) do|promise|take on)(?: (?:on )?(?P<ref>{_DAY}))?")
_OPEN = (
    re.compile(rf"open (?:(?:my|the) )?(?P<ref>{_NAME}) notes"),
    re.compile(rf"open (?:(?:my|the) )?notes from (?:on )?(?P<ref>{_NAME})"),
)
# A bare "delete my notes" / "delete all my notes" is the memory wipe (memory_command runs first): every
# phrase here has a name, a day or "meeting" before "notes".
_DELETE = (
    re.compile(rf"delete (?:my|the) (?P<ref>{_NAME}) notes"),
    re.compile(rf"delete (?:(?:my|the) )?notes from (?:on )?(?P<ref>{_NAME})"),
    re.compile(rf"delete (?P<ref>{_DAYS}) notes"),
    re.compile(rf"delete (?P<ref>{_DAYS}) (?P<name>{_NAME}) notes"),
)
_DELETE_ALL = re.compile(r"delete all (?:my |the )?meeting notes")
_DELETE_OLD = re.compile(r"delete (?:my |the )?old(?:er)? meeting notes")
OLD_DAYS = 30  # "delete old meeting notes" when ARVEX_NOTES_KEEP_DAYS isn't set


@dataclass(frozen=True)
class Ask:
    kind: str  # read, commitments, open, delete, delete_all or delete_old
    day: str = ""  # today, yesterday, this morning or a weekday; "" when not asked by day
    name: str = ""  # words of a meeting name; "" when latest or by day
