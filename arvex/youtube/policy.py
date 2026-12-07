"""The policy checklist every Short must pass before it reaches Dilshan.

Plain data, standard library only: no network, no microphone, no API key.
The review step (#845) loads it and records a result for each item.

The channel rules live in `policy_rules.py` (#1768). Every name there is imported back here, so
`from arvex.youtube.policy import X` keeps working.
"""

from __future__ import annotations

from dataclasses import dataclass
from enum import Enum

from .dialogue import LINES_MAX, LINES_MIN, OPPONENTS  # noqa: F401
from .policy_rules import (  # noqa: F401
    _AMOUNT,
    _HANDLE,
    _MONEY,
    _OWN,
    _PER,
    _QUESTION_LINK,
    _SENTENCE_END,
    OWN_CAST,
    QUESTION_WORDS_MAX,
    REAL_NAMES,
    RULE_ACCOUNT,
    RULE_CAST,
    RULE_MONEY,
    RULE_REAL,
    T6_OPPONENTS,
    RuleBreak,
    _plain,
    content_problems,
    dialogue_problems,
    question_problems,
    said_problems,
)


class Check(str, Enum):
    """Who answers an item: ARVEX itself, or Dilshan."""

    AUTO = "auto"
    NEEDS_OWNER = "needs_owner"


@dataclass(frozen=True)
class PolicyItem:
    id: str
    question: str
    check: Check
    why: str


CHECKLIST: tuple[PolicyItem, ...] = (
    PolicyItem(
        "real_value",
        "Does it teach one thing a viewer can use today?",
        Check.NEEDS_OWNER,
        "YouTube demonetises mass-produced videos with no real value.",
    ),
    PolicyItem(
        "not_repetitive",
        "Is it different from the last twenty Shorts?",
        Check.AUTO,
        "Repetitive videos are targeted by the inauthentic-content policy.",
    ),
    PolicyItem(
        "licensed_media",
        "Does every clip, image and track have a licence?",
        Check.AUTO,
        "Every asset in the manifest needs a source and a licence.",
    ),
    PolicyItem(
        "facts_sourced",
        "Does every fact have a source?",
        Check.AUTO,
        "Every claim in the manifest needs a source link.",
    ),
    PolicyItem(
        "content_rules",
        "Channel rules: our own characters, no real accounts, no money promises?",
        Check.AUTO,
        "The style library's rules: copy the style, never the video, and never promise money.",
    ),
    PolicyItem(
        "synthetic_label",
        "Is the AI content label set, if this Short needs it?",
        Check.NEEDS_OWNER,
        "Realistic synthetic content must be labelled at upload.",
    ),
    PolicyItem(
        "honest_title_thumbnail",
        "Do the title and thumbnail match what the Short shows?",
        Check.NEEDS_OWNER,
        "Misleading titles and thumbnails break YouTube's policies.",
    ),
    PolicyItem(
        "no_private_info",
        "Is the screen free of names, emails and notifications?",
        Check.NEEDS_OWNER,
        "Screen captures can leak Dilshan's private information.",
    ),
)

# Asked for long videos only (#1114), so Shorts never see it. Kept out of CHECKLIST on purpose.
LONG_OWNER_ITEMS: tuple[PolicyItem, ...] = (
    PolicyItem(
        "tools_tested",
        "Did you test every tool in this video yourself?",
        Check.NEEDS_OWNER,
        "A video that says a tool was tested must be true: no claim without a real try.",
    ),
)

REQUIRED_IDS: frozenset[str] = frozenset(
    {
        "real_value",
        "not_repetitive",
        "licensed_media",
        "facts_sourced",
        "content_rules",
        "synthetic_label",
        "honest_title_thumbnail",
    }
)


def checklist() -> tuple[PolicyItem, ...]:
    """All items, in the order they are asked."""
    return CHECKLIST


def item(item_id: str) -> PolicyItem:
    """One item by id. Raises KeyError for an unknown id."""
    for entry in (*CHECKLIST, *LONG_OWNER_ITEMS):
        if entry.id == item_id:
            return entry
    raise KeyError(item_id)
