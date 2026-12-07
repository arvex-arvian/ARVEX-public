"""What the YouTube stats skill says aloud (moved out of `youtube_stats.py`, #1751)."""

from __future__ import annotations

import re
import unicodedata

from ..youtube.analytics import SHORTS_VIEWS_TARGET, SUBS_TARGET, ShortStats, Snapshot, rank_shorts
from .timers import spoken_duration

SAID_NOT_CONNECTED = "YouTube isn't connected yet. The setup guide shows how."
SAID_STILL_NOT_CONNECTED = "YouTube still isn't connected."
SAID_UNREACHABLE = "YouTube isn't answering just now."  # down, slow, or this PC is offline: so it blames no one
SAID_REPORT_SAVED = "This week's YouTube report is saved in your requests folder, under earning."
SAID_REPORT_FAILED = "I couldn't save the YouTube report."
SAID_NO_DATA = "YouTube has no numbers for this week yet, so there's nothing to report."
SAID_NO_DATA_REPORT = "YouTube has no numbers for this week yet, so I haven't written a report."
SAID_NO_SHORTS = "There are no Shorts yet."
SAID_NO_VIEWS = "None of this week's Shorts has views yet."
SAID_BOTH_MET = "You've passed both Partner Program marks. YouTube decides the rest when you apply."


# ---- what is said aloud ----

def _grouped(n: float) -> str:
    return f"{int(n):,}"


def spoken_count(n: int) -> str:
    """"840", "about 3,400", "about 12 thousand", "about 1.2 million". Says "about" only when rounded."""
    n = max(0, int(n))
    if n < 1_000:
        return str(n)
    if n < 10_000:
        rounded = int(n / 100 + 0.5) * 100
        if rounded >= 10_000:
            return "about 10 thousand"
        return _grouped(rounded) if rounded == n else f"about {_grouped(rounded)}"
    if n < 1_000_000:
        rounded = int(n / 1_000 + 0.5) * 1_000
        if rounded >= 1_000_000:
            return "about 1 million"
        return f"{rounded // 1_000} thousand" if rounded == n else f"about {rounded // 1_000} thousand"
    tenths = int(n / 100_000 + 0.5)
    million = f"{tenths // 10}" if tenths % 10 == 0 else f"{tenths / 10:.1f}"
    return f"about {million} million"


def views_text(n: int) -> str:
    return f"{spoken_count(n)} {'view' if n == 1 else 'views'}"


def subs_text(net: int) -> str:
    if net > 0:
        return f"{net} new {'subscriber' if net == 1 else 'subscribers'}"
    if net == 0:
        return "no new subscribers"
    return f"you lost {-net} {'subscriber' if net == -1 else 'subscribers'}"


def _shorts_progress(count: int) -> str:
    """The count, never rounded up to the target."""
    text = spoken_count(count)
    return "just under 10 million" if count < SHORTS_VIEWS_TARGET and text.endswith("10 million") else text


def spoken_status(snap: Snapshot) -> str:
    s, p = snap.summary, snap.progress
    first = f"In the last 7 days you had {views_text(s.views)} and {subs_text(s.subs_net)}."
    subs_met = p.subscribers.value >= SUBS_TARGET
    shorts_met = p.shorts_views.value >= SHORTS_VIEWS_TARGET
    if subs_met and shorts_met:
        return f"{first} {SAID_BOTH_MET}"
    subs_said = (f"{p.subscribers.value:,}" if p.subscribers.value < 10_000 else spoken_count(p.subscribers.value))
    subs_part = "you've passed 1,000 subscribers" if subs_met else f"you're at {subs_said} of 1,000 subscribers"
    if shorts_met:
        shorts_part = "you've passed the 10 million Shorts views"
    else:
        lead = "you're at " if subs_met else ""
        shorts_part = f"{lead}{_shorts_progress(p.shorts_views.value)} of the 10 million Shorts views"
    return f"{first} For the Partner Program {subs_part}, and {shorts_part}."


def clean_title(title: str, words: int = 10) -> str:
    """As written, minus URLs, #hashtags and emoji, cut to the first `words` words."""
    t = re.sub(r"https?://\S+|www\.\S+|#\w+", " ", title)
    t = "".join(c for c in t if unicodedata.category(c) not in ("So", "Sk", "Cs", "Cf", "Mn"))
    return " ".join(t.split()[:words])


def spoken_best(shorts: list[ShortStats]) -> str:
    if not shorts:
        return SAID_NO_SHORTS
    best = rank_shorts(shorts)[0][0]
    if best.views == 0:
        return SAID_NO_VIEWS
    title = clean_title(best.title)
    name = f'"{title}"' if title else "an untitled Short"
    if len(shorts) == 1:
        return f"Your only Short this week was {name}, with {views_text(best.views)}."
    length = spoken_duration(round(best.avg_view_seconds))
    if best.avg_view_seconds >= max(s.avg_view_seconds for s in shorts):
        tail = f"People watched it for {length} on average, the longest of the week, which probably helped."
    else:
        tail = f"People watched about {length} of it on average."
    return f"Your best Short this week was {name}, with {views_text(best.views)}. {tail}"
