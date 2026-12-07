"""Saved meeting notes: parsing a request, the day words and the commitments line. Split from meeting_notes.py
(#1748)."""

from __future__ import annotations

import re
from datetime import date, datetime, timedelta

from ..commands import _plain_sentence
from ..notes.messages import COMMITMENTS, COMMITMENTS_MORE, NOTHING_TAKEN_ON, ROUGH_NO_COMMITMENTS
from ..notes.store import SavedMeeting, known
from ..notes.summarize import SPOKEN_ITEM_WORDS
from ._meeting_notes_text import (
    _COMMITMENTS,
    _DAY,
    _DAYS,
    _DELETE,
    _DELETE_ALL,
    _DELETE_OLD,
    _LATEST,
    _NOT_A_NAME,
    _OPEN,
    _READ,
    _WEEKDAYS,
    SPOKEN_COMMITMENTS,
    Ask,
)


def day_date(word: str, today: date) -> date:
    """The date of a day word: today, yesterday, or the latest such weekday (counting today) within a week."""
    if word == "yesterday":
        return today - timedelta(days=1)
    if word in _WEEKDAYS:
        return today - timedelta(days=(today.weekday() - _WEEKDAYS.index(word)) % 7)
    return today


def day_label(word: str) -> str:
    """How a day is said after "from": "today", "yesterday", "this morning" or "Tuesday"."""
    return word.capitalize() if word.lower() in _WEEKDAYS else word


def _said_on(word: str) -> str:
    return f"on {word.capitalize()}" if word.lower() in _WEEKDAYS else word


def when_said(start: datetime, today: date) -> str:
    """When a saved meeting was, as spoken. Never a date."""
    days = (today - start.date()).days
    weekday = start.strftime("%A")
    if days <= 0:
        return "today"
    if days == 1:
        return "yesterday"
    if days < 7:
        return weekday
    return f"last {weekday}" if days < 14 else "a while back"


def _ref(ref: str) -> tuple[str, str] | None:
    """(day, name) for the words after "my" or "from": one of them is "". None if it can't be a ref."""
    ref = ref.removeprefix("on ").strip()
    if re.fullmatch(_DAYS, ref):
        return (ref[:-1] if ref.endswith("ys") else ref), ""
    if re.fullmatch(_DAY, ref):
        return ref, ""
    if not ref or ref in _NOT_A_NAME:
        return None
    return "", "" if ref in _LATEST else ref


def parse(text: str, slugs: set[str]) -> Ask | None:
    """What a short whole sentence asks for, or None. ``slugs``: the meeting names saved so far."""
    t = _plain_sentence(text)
    m = _COMMITMENTS.fullmatch(t)
    if m:
        return Ask("commitments", day=m.group("ref") or "")
    if _DELETE_ALL.fullmatch(t):
        return Ask("delete_all")
    if _DELETE_OLD.fullmatch(t):
        return Ask("delete_old")
    for pattern in _DELETE:
        m = pattern.fullmatch(t)
        ref = _ref(m.group("ref")) if m else None
        if ref is None:
            continue
        day, name = ref
        if "name" in pattern.groupindex:  # "delete today's standup notes": the day picks, the name must agree
            name = m.group("name")
            if name in _NOT_A_NAME or name in _LATEST:
                name = ""
        return Ask("delete", day=day, name=name)
    for kind, patterns in (("read", _READ), ("open", _OPEN)):
        for pattern in patterns:
            m = pattern.fullmatch(t)
            ref = _ref(m.group("ref")) if m else None
            if ref is None:
                continue
            day, name = ref
            if kind == "open" and name and not known(slugs, name):
                continue  # "open my X notes" is ours only for a name we saved; else it is for the apps or Claude
            return Ask(kind, day=day, name=name)
    return None


def _join(items: list[str]) -> str:
    return items[0] if len(items) == 1 else ", ".join(items[:-1]) + " and " + items[-1]


def _short(text: str) -> str:
    return " ".join(text.rstrip(". ").split()[:SPOKEN_ITEM_WORDS])


def commitments_line(meetings: list[SavedMeeting], day: str) -> str:
    """What was taken on across ``meetings`` (oldest first), without repeats, up to three."""
    items: list[str] = []
    seen: set[str] = set()
    for meeting in meetings:
        for item in meeting.summary.my_commitments:
            key = " ".join(item.lower().split())
            if key and key not in seen:
                seen.add(key)
                items.append(_short(item))
    if not items:
        if any(m.summary.rough for m in meetings):
            return ROUGH_NO_COMMITMENTS
        return NOTHING_TAKEN_ON.format(day=_said_on(day))
    line = COMMITMENTS.format(Day=_said_on(day).capitalize(), items=_join(items[:SPOKEN_COMMITMENTS]))
    extra = len(items) - SPOKEN_COMMITMENTS
    return line + COMMITMENTS_MORE.format(n=extra) if extra > 0 else line
