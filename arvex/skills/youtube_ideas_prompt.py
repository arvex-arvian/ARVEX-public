"""YouTube Shorts ideas, split out of youtube_ideas.py (#1745): building the prompt, reading Claude's answer and
this week's titles, and saying the list."""

from __future__ import annotations

import json

from ..tools.base import wrap_untrusted
from ..youtube.analytics import Insights
from . import youtube_stats as ys
from .youtube_ideas_feeds import _seed_title
from .youtube_ideas_store import Idea, Seed
from .youtube_ideas_words import _NUMBERS, HOOK_WORDS, PAST_CHARS, PAST_TITLES, TITLE_WORDS, _clip_words, key

# --- generating ---


def parse_ideas(text: str, seeds: list[Seed]) -> list[Idea]:
    """Well-formed items of the first JSON array in `text`. Raises ValueError if there is none."""
    start, end = text.find("["), text.rfind("]")
    if start < 0 or end < start:
        raise ValueError("no array")
    items = json.loads(text[start : end + 1])
    if not isinstance(items, list):
        raise ValueError("not a list")
    labels = {s.source for s in seeds}
    out: list[Idea] = []
    for item in items:
        if not isinstance(item, dict) or not isinstance(item.get("title"), str):
            continue
        title = _clip_words(item["title"], TITLE_WORDS)
        hook = item.get("hook")
        source = item.get("source")
        if key(title):
            out.append(Idea("", title, _clip_words(hook, HOOK_WORDS) if isinstance(hook, str) else "",
                            source if source in labels else "brain", "new", ""))
    return out


def build_prompt(past: list[str], seeds: list[Seed], avoid: list[str] | None = None) -> str:
    used, size = [], 0
    for title in past[:PAST_TITLES]:
        size += len(title) + 3
        if size > PAST_CHARS:
            break
        used.append(f"- {title}")
    parts = ["Already used:\n" + ("\n".join(used) if used else "(none yet)")]
    if seeds:
        lines = "\n".join(f"[{s.source}] {s.title}" for s in seeds)
        parts.append("Seeds:\n" + wrap_untrusted(lines, "ideas-sources"))
    if avoid:
        parts.append("Did poorly:\n" + wrap_untrusted("\n".join(f"- {t}" for t in avoid), "ideas-stats"))
    return "\n\n".join(parts)


def stats_titles(insights: Insights) -> tuple[list[str], list[str]]:
    """(did well, did poorly) as cleaned titles, at most 3 each. A Short with no views did not do well, and a title
    in the first list is never in the second (with few Shorts the best and worst overlap)."""
    def clean(items) -> list[str]:
        out: list[str] = []
        for s in items:
            title = _seed_title(ys.clean_title(s.title, TITLE_WORDS))
            if title and title not in out:
                out.append(title)
        return out

    well = clean(s for s in insights.best if s.views > 0)
    return well, [t for t in clean(insights.worst) if t not in well]


def _say_list(titles: list[str]) -> str:
    return " ".join(f"{_NUMBERS[i].capitalize()}. {t.rstrip('.')}." for i, t in enumerate(titles))
