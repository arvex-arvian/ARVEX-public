"""The "Top 5" countdown data (#1104): the ranking a T4 Short carries in `script.json`.

Items are stored in spoken order (countdown, #1 last), so `point[i]` is the spoken line for `items[i]`. Pure data and
checks, standard library only: no network, no ffmpeg. `parse_ranking` is lenient about the shape (a missing name
becomes "") and `ranking_problems` says in plain words what is wrong, so the Short writer can ask the model to fix it.
"""

from __future__ import annotations

import json
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path

TEMPLATE = "T4"
MIN_ITEMS, MAX_ITEMS = 5, 7
NAME_WORDS = 4
REASON_MAX = 90
TITLE_LINES = 2
TEXT_CAP = 200  # a longer string is cut on reading: it can't be a card, and Pillow never gets a huge one
_EDGE = ".,!?:;\"'()"


@dataclass(frozen=True)
class RankItem:
    rank: int
    name: str
    reason: str


@dataclass(frozen=True)
class Ranking:
    title: list[str]  # one or two lines for the opening card
    keywords: list[str]  # words of the title drawn in the accent colour
    items: list[RankItem]  # spoken order: highest rank number first, #1 last

    def to_json(self) -> dict:
        return {"title": self.title, "keywords": self.keywords,
                "items": [{"rank": i.rank, "name": i.name, "reason": i.reason} for i in self.items]}

    def texts(self) -> list[str]:
        """Every string on the cards, for the channel-rule checks."""
        return [*self.title, *self.keywords, *(t for i in self.items for t in (i.name, i.reason))]

    def map_text(self, fix: Callable[[str], str]) -> Ranking:
        return Ranking([fix(t) for t in self.title], [fix(k) for k in self.keywords],
                       [RankItem(i.rank, fix(i.name), fix(i.reason)) for i in self.items])


def _text(value: object) -> str:
    return " ".join(value.split())[:TEXT_CAP] if isinstance(value, str) else ""


def _texts(value: object) -> list[str]:
    if isinstance(value, str):
        value = [value]
    return [t for t in (_text(v) for v in value) if t] if isinstance(value, list) else []


def parse_ranking(data: object) -> Ranking | None:
    """The ranking in a reply or a saved `script.json`; None when it isn't an object with a list of items."""
    if not isinstance(data, dict) or not isinstance(data.get("items"), list):
        return None
    items = []
    for raw in data["items"][:MAX_ITEMS + 3]:  # a few over the limit are kept, so the problem can be counted
        if not isinstance(raw, dict):
            raw = {}
        rank = raw.get("rank")
        items.append(RankItem(rank if isinstance(rank, int) and not isinstance(rank, bool) else 0,
                              _text(raw.get("name")), _text(raw.get("reason"))))
    return Ranking(_texts(data.get("title")), _texts(data.get("keywords")), items)


def _words(text: str) -> set[str]:
    return {w.strip(_EDGE).lower() for w in text.split()}


def ranking_problems(ranking: Ranking, point: list[str]) -> list[str]:
    """What is wrong with the ranking, in words the model can act on. Empty when it is whole."""
    found: list[str] = []
    k = len(ranking.items)
    if not MIN_ITEMS <= k <= MAX_ITEMS:
        found.append(f"the ranking has {k} items, need {MIN_ITEMS} to {MAX_ITEMS}")
    if [i.rank for i in ranking.items] != list(range(k, 0, -1)):
        found.append(f"the ranks must count down from {k} to 1 with no repeats, number 1 last")
    for item in ranking.items:
        label = f"rank {item.rank}"
        if not item.name:
            found.append(f"{label} has no name")
        elif len(item.name.split()) > NAME_WORDS:
            found.append(f"{label}'s name is longer than {NAME_WORDS} words")
        if not item.reason:
            found.append(f"{label} has no reason")
        elif len(item.reason) > REASON_MAX:
            found.append(f"{label}'s reason is longer than {REASON_MAX} characters")
    names = [i.name.casefold() for i in ranking.items if i.name]
    if len(set(names)) != len(names):
        found.append("two items have the same name")
    if len(point) != k:
        found.append(f"{len(point)} point lines for {k} ranking items, need one each in the same order")
    if not 1 <= len(ranking.title) <= TITLE_LINES:
        found.append(f"the ranking title needs 1 or {TITLE_LINES} lines")
    title_words = _words(" ".join(ranking.title))
    if any(not _words(word) <= title_words for word in ranking.keywords):
        found.append("every keyword must be a word of the title")
    return found


def shot_texts(ranking: Ranking, end_line: str) -> list[str]:
    """The shot list ARVEX writes itself for a T4 Short: title card, one card per item, plain end card."""
    return [f"title: {' '.join(ranking.title)}",
            *(f"title: #{i.rank} {i.name}" for i in ranking.items), f"title: {end_line}"]


def load(folder: Path) -> tuple[Ranking, str | None] | None:
    """The whole ranking and channel id saved in a Short folder's `script.json`; None for any other Short, an
    older file or a ranking that isn't whole (those get the plain title cards)."""
    try:
        data = json.loads((folder / "script.json").read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None
    if not isinstance(data, dict) or data.get("template") != TEMPLATE:
        return None
    ranking = parse_ranking(data.get("ranking"))
    point = data.get("point")
    if ranking is None or not isinstance(point, list) or ranking_problems(ranking, point):
        return None
    channel = data.get("channel")
    return ranking, channel if isinstance(channel, str) else None
