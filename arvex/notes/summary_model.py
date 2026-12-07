"""The meeting summary's shape and its cleaning (#357), moved out of `summarize.py` (#1740).

Limits, `ActionItem`, `MeetingSummary`, and the helpers that turn any reply into plain, short, de-duplicated
lines. Nothing here logs the transcript, the topic or any item.
"""

from __future__ import annotations

import re
from dataclasses import dataclass

PART_CHARS = 60_000  # about 15k tokens; a one-hour meeting is about 50k characters, so one call
MAX_PARTS = 4  # about four hours; the rest of a longer meeting gets the rough list
MAX_TOKENS = 1200
CALL_TIMEOUT = 10.0
DEADLINE_SECONDS = 12.0  # across every part and retry
RETRY_MIN_SECONDS = 4.0  # a retry starts only if at least this much of the deadline is left
MIN_WORDS = 30  # fewer spoken words than this is "nothing to summarise", with no call
MAX_ITEM_CHARS = 200
MAX_ITEMS = 10
MAX_SUMMARY_CHARS = 400
MAX_TOPIC_CHARS = 100
SPOKEN_MAX_WORDS = 60
SPOKEN_MAX_ITEMS = 3
SPOKEN_ITEM_WORDS = 15


@dataclass(frozen=True)
class ActionItem:
    what: str
    who: str = ""  # "" if nobody was named
    when: str = ""  # only if a day or date was said, as spoken ("Friday"); not parsed here


@dataclass(frozen=True)
class MeetingSummary:
    summary: str  # at most 400 characters, plain text
    decisions: tuple[str, ...] = ()
    action_items: tuple[ActionItem, ...] = ()
    blockers: tuple[str, ...] = ()
    my_commitments: tuple[str, ...] = ()
    rough: bool = False  # True: the local keyword list, nothing from Claude
    parts: int = 0  # Claude calls that produced a result (0: local only, empty or fallback)
    failed: bool = False  # True: Claude was meant to write it and the rough list stands in

    def to_dict(self) -> dict:
        return {
            "summary": self.summary,
            "decisions": list(self.decisions),
            "action_items": [{"what": a.what, "who": a.who, "when": a.when} for a in self.action_items],
            "blockers": list(self.blockers),
            "my_commitments": list(self.my_commitments),
            "rough": self.rough,
            "parts": self.parts,
            "failed": self.failed,
        }

    @classmethod
    def from_dict(cls, d: dict) -> MeetingSummary:
        return cls(
            summary=_clean(d.get("summary", ""), MAX_SUMMARY_CHARS),
            decisions=_clean_list(d.get("decisions", ())),
            action_items=_clean_items(d.get("action_items", ())),
            blockers=_clean_list(d.get("blockers", ())),
            my_commitments=_clean_list(d.get("my_commitments", ())),
            rough=bool(d.get("rough", False)),
            parts=int(d.get("parts", 0)),
            failed=bool(d.get("failed", False)),
        )

    @property
    def has_content(self) -> bool:
        return bool(self.decisions or self.action_items or self.blockers or self.my_commitments)


# --- cleaning ------------------------------------------------------------

_MARKDOWN = re.compile(r"[*_`#>~|\[\]]+")
_BULLET = re.compile(r"^\s*(?:[-+•]|\d+[.)])\s+")


def _clean(value: object, limit: int = MAX_ITEM_CHARS) -> str:
    """One plain line: no newlines, markdown or bullets, cut at ``limit`` characters on a word edge."""
    if not isinstance(value, str):
        return ""
    text = _BULLET.sub("", value.replace("\r", " ").replace("\n", " "))
    text = " ".join(_MARKDOWN.sub("", text).split())
    if len(text) > limit:
        head = text[:limit]
        text = head.rsplit(" ", 1)[0] if " " in head else head
    return text.strip()


def _clean_list(values: object) -> tuple[str, ...]:
    if not isinstance(values, (list, tuple)):
        return ()
    return _dedupe(tuple(c for c in (_clean(v) for v in values) if c))[:MAX_ITEMS]


def _clean_items(values: object) -> tuple[ActionItem, ...]:
    if not isinstance(values, (list, tuple)):
        return ()
    items: list[ActionItem] = []
    for value in values:
        if isinstance(value, str):
            value = {"what": value}
        if not isinstance(value, dict):
            continue
        what = _clean(value.get("what", ""))
        if what:
            items.append(ActionItem(what, _clean(value.get("who", ""), 60), _clean(value.get("when", ""), 60)))
    return _dedupe_items(items)[:MAX_ITEMS]


def _norm(text: str) -> str:
    return " ".join(re.sub(r"[^\w\s]", " ", text.lower()).split())


def _dedupe(values: tuple[str, ...]) -> tuple[str, ...]:
    seen: set[str] = set()
    kept: list[str] = []
    for value in values:
        key = _norm(value)
        if key and key not in seen:
            seen.add(key)
            kept.append(value)
    return tuple(kept)


def _dedupe_items(items: list[ActionItem]) -> tuple[ActionItem, ...]:
    seen: set[str] = set()
    kept: list[ActionItem] = []
    for item in items:
        key = _norm(item.what)
        if key and key not in seen:
            seen.add(key)
            kept.append(item)
    return tuple(kept)
