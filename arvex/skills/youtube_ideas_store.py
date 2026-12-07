"""YouTube Shorts ideas, split out of youtube_ideas.py (#1745): the Seed, Stats and Idea records and IdeaStore,
the `ideas.json` file."""

from __future__ import annotations

import json
import os
import re
import time
from collections.abc import Awaitable, Callable
from dataclasses import asdict, dataclass
from datetime import date
from pathlib import Path

from ..youtube.analytics import Insights
from .youtube_ideas_words import STATUSES, key, log


@dataclass(frozen=True)
class Seed:
    """Raw material for the prompt, never spoken as-is."""

    title: str
    source: str  # "changelog" | "rss:<host>" | "stats"


@dataclass(frozen=True)
class Stats:
    """What this week's results add to a run. Titles only: no number, id or date is ever kept here."""

    well: list[str]  # titles that did well: they become seeds sourced "stats"
    poorly: list[str]  # titles that did poorly: only ever a block to steer away from
    notice: str = ""  # spoken before the list, "" when the stats were read fine


StatsFetch = Callable[[], Awaitable[Insights]]
IdeaSource = Callable[[], Awaitable[list[Seed]]]
Generate = Callable[[str, str], Awaitable[str]]  # (system, user) -> text; tests pass a fake


@dataclass
class Idea:
    id: str  # "yt-0001", counts up, never reused
    title: str
    hook: str
    source: str
    status: str  # new | picked | made | posted | skipped
    created: str  # ISO date


class IdeaStore:
    """`ideas.json`. Blocking: call it through asyncio.to_thread and behind one lock."""

    def __init__(self, path: Path) -> None:
        self.path = path
        self.ideas: list[Idea] = []
        self.last_list: list[str] = []  # ids of the last list read out
        self.last_touched: str | None = None  # the last picked/skipped idea

    def load(self) -> None:
        """Missing file: empty. Corrupt file: kept as `.bad-<stamp>`, then empty."""
        self.ideas, self.last_list, self.last_touched = [], [], None
        try:
            raw = self.path.read_text(encoding="utf-8")
        except FileNotFoundError:
            return
        except OSError as exc:
            log.warning("Could not read the Shorts ideas file (%s); starting empty", type(exc).__name__)
            return
        try:
            data = json.loads(raw)
            ideas = [Idea(**{f: str(i[f]) for f in Idea.__dataclass_fields__}) for i in data["ideas"]]
            if any(i.status not in STATUSES for i in ideas):
                raise ValueError("bad status")
            ids = {i.id for i in ideas}
            last_list = [str(x) for x in data.get("last_list", []) if str(x) in ids]
            touched = data.get("last_touched")
            self.ideas, self.last_list = ideas, last_list
            self.last_touched = touched if touched in ids else None
        except (ValueError, KeyError, TypeError, AttributeError):
            self.ideas, self.last_list, self.last_touched = [], [], None
            bad = self.path.with_name(f"{self.path.name}.bad-{time.strftime('%Y%m%d-%H%M%S')}")
            try:
                os.replace(self.path, bad)
                log.warning("The Shorts ideas file was unreadable; kept as %s and started a new one", bad.name)
            except OSError as exc:
                log.warning("The Shorts ideas file was unreadable and could not be moved (%s)", type(exc).__name__)

    def save(self) -> None:
        """Write to a temp file, then replace; one retry because Windows may hold the file for a moment."""
        data = {
            "version": 1,
            "ideas": [asdict(i) for i in self.ideas],
            "last_list": self.last_list,
            "last_touched": self.last_touched,
        }
        self.path.parent.mkdir(parents=True, exist_ok=True)
        tmp = self.path.with_name(self.path.name + ".tmp")
        tmp.write_text(json.dumps(data, indent=2, ensure_ascii=False), encoding="utf-8")
        try:
            os.replace(tmp, self.path)
        except OSError:
            time.sleep(0.2)
            os.replace(tmp, self.path)

    def titles(self) -> list[str]:
        """Every title, any status, newest first."""
        return [i.title for i in reversed(self.ideas)]

    def get(self, idea_id: str) -> Idea | None:
        return next((i for i in self.ideas if i.id == idea_id), None)

    def new_idea(self, title: str, hook: str, source: str) -> Idea:
        top = max((int(m.group(1)) for i in self.ideas if (m := re.fullmatch(r"yt-(\d+)", i.id))), default=0)
        return Idea(f"yt-{top + 1:04d}", title, hook, source, "new", date.today().isoformat())

    def fresh(self, candidates: list[Idea]) -> list[Idea]:
        """The candidates whose title is not taken yet, also within the batch itself."""
        taken = {key(i.title) for i in self.ideas}
        out: list[Idea] = []
        for c in candidates:
            k = key(c.title)
            if k and k not in taken:
                taken.add(k)
                out.append(c)
        return out

    def add(self, ideas: list[Idea]) -> list[Idea]:
        """Keep the ideas whose title is new, give each a fresh id, save. Raises OSError if the save fails."""
        added: list[Idea] = []
        for c in self.fresh(ideas):
            idea = self.new_idea(c.title, c.hook, c.source)
            self.ideas.append(idea)
            added.append(idea)
        self.last_list = [i.id for i in added]
        self.last_touched = None
        self.save()
        return added

    def set_status(self, idea_id: str, status: str) -> Idea:
        """Change one idea and save; on a failed save the change is undone and OSError is raised."""
        idea = self.get(idea_id)
        if idea is None:
            raise KeyError(idea_id)
        before, touched = idea.status, self.last_touched
        idea.status, self.last_touched = status, idea_id
        try:
            self.save()
        except OSError:
            idea.status, self.last_touched = before, touched
            raise
        return idea
