"""What ARVEX says about a meeting summary (#357), moved out of `summarize.py` (#1740)."""

from __future__ import annotations

import re

from .messages import (
    NOTHING_DECIDED,
    NOTHING_TO_SUMMARISE,
    ROUGH_FAILED,
    ROUGH_LOCAL,
)
from .summary_model import SPOKEN_ITEM_WORDS, SPOKEN_MAX_ITEMS, SPOKEN_MAX_WORDS, MeetingSummary

_NUMBER_WORDS = ("zero", "one", "two", "three", "four", "five", "six", "seven", "eight", "nine", "ten")


def _number(n: int) -> str:
    return _NUMBER_WORDS[n] if 0 <= n < len(_NUMBER_WORDS) else str(n)


def _cut_words(text: str, limit: int) -> str:
    words = text.split()
    return " ".join(words[:limit]) if len(words) > limit else text


def _item_sentences(s: MeetingSummary) -> list[str]:
    out = [f"You said you'd {_cut_words(c.rstrip('.'), SPOKEN_ITEM_WORDS)}." for c in s.my_commitments]
    out += [f"Agreed, {_cut_words(d.rstrip('.'), SPOKEN_ITEM_WORDS)}." for d in s.decisions]
    out += [f"Blocker, {_cut_words(b.rstrip('.'), SPOKEN_ITEM_WORDS)}." for b in s.blockers]
    for a in s.action_items:
        what = _cut_words(a.what.rstrip("."), SPOKEN_ITEM_WORDS)
        by = f" by {a.when}" if a.when else ""
        out.append(f"{a.who} will {what}{by}." if a.who else f"Still to do, {what}{by}.")
    return out


def _rough_body(s: MeetingSummary) -> str:
    n = len(s.action_items)
    if not n:
        return "I didn't spot any action items."
    noun = "action item" if n == 1 else "action items"
    first = _cut_words(s.action_items[0].what.rstrip("."), 12)
    return f"I spotted {_number(n)} possible {noun}. The first was {first}."


def spoken(s: MeetingSummary, topic: str = "") -> str:
    """What ARVEX reads out: about 20 seconds, at most 60 words and 3 items, opening with the count."""
    if s.rough:
        return f"{ROUGH_FAILED if s.failed else ROUGH_LOCAL} {_rough_body(s)}"
    if not s.has_content and not s.parts:
        return NOTHING_TO_SUMMARISE
    sentences = _item_sentences(s)
    if not sentences:
        first = _cut_words(re.split(r"(?<=[.!?])\s+", s.summary)[0], 25).rstrip(".") if s.summary else ""
        return f"{NOTHING_DECIDED} In short, {first}." if first else NOTHING_DECIDED
    shown = sentences[:SPOKEN_MAX_ITEMS]
    while True:
        count = len(shown)
        about = f" on {topic}" if topic else ""
        opening = f"{_number(count).capitalize()} {'thing' if count == 1 else 'things'} from the meeting{about}."
        extra = len(sentences) - count
        more = ""
        if extra == 1:
            more = "There's one more on the list."
        elif extra > 1:
            more = f"There are {_number(extra)} more on the list."
        text = " ".join(part for part in (opening, *shown, more) if part)
        if len(text.split()) <= SPOKEN_MAX_WORDS or count == 1:
            return text
        shown = shown[:-1]
