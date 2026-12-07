"""The spoken "what did you do today?" summary of the action log (#50), split from actionlog.py (#1734).

It reads entries only. `arvex.actionlog` re-exports every name here.
"""

from __future__ import annotations

from collections import Counter
from datetime import date, datetime

# What each tool is called in a spoken summary: (one, many).
_PHRASES = {
    "set_face": ("changed my face", "changed my face {n} times"),
    "set_voice": ("changed my voice", "changed my voice {n} times"),
    "set_screens": ("changed the screens", "changed the screens {n} times"),
    "console": ("opened my console", "opened my console {n} times"),
    "sleep": ("went to sleep", "went to sleep {n} times"),
    "interruptions": ("changed interruptions", "changed interruptions {n} times"),
    "opening_music": ("changed my opening music", "changed my opening music {n} times"),
    "memory_page": ("opened my memory page", "opened my memory page {n} times"),
    "remember": ("remembered something", "remembered {n} things"),
    "suggest_memory": ("suggested something to remember", "suggested {n} things to remember"),
    "forget_memory": ("forgot something", "forgot {n} things"),
    "lists": ("worked on a list", "worked on your lists {n} times"),
    "get_weather": ("checked the weather", "checked the weather {n} times"),
    "look_at_screen": ("looked at your screen", "looked at your screen {n} times"),
    "email_unread": ("checked your mail", "checked your mail {n} times"),
    "email_read": ("read an email", "read {n} emails"),
    "about_arvex": ("looked up details about myself", "looked up details about myself {n} times"),
}
MAX_LISTED = 5


def _phrase(tool: str, n: int) -> str:
    one, many = _PHRASES.get(tool, (f"used {tool.replace('_', ' ')}", f"used {tool.replace('_', ' ')} {{n}} times"))
    return (one if n == 1 else many).format(n=n)


def _count(n: int, noun: str) -> str:
    return f"{n} {noun}" if n == 1 else f"{n} {noun}s"


def summarise(entries: list[dict], today: date) -> str:
    """A short speakable summary of the entries made on `today` (local date)."""
    done: Counter[str] = Counter()
    declined = 0
    for entry in entries:
        try:
            when = datetime.fromisoformat(entry["time"])
            local = when.astimezone() if when.tzinfo else when
            if local.date() != today:
                continue
        except (ValueError, TypeError):
            continue
        tool = entry.get("tool")
        if not isinstance(tool, str) or not tool:
            continue
        if entry.get("decision") == "allowed":
            done[tool] += 1
        else:
            declined += 1
    if not done and not declined:
        return "Nothing yet today."
    parts = []
    total = sum(done.values())
    if total:
        listed = [_phrase(tool, n) for tool, n in done.most_common(MAX_LISTED)]
        rest = len(done) - len(listed)
        if rest > 0:
            listed.append(f"{rest} other {'thing' if rest == 1 else 'things'}")
        head = f"I took {_count(total, 'action')} today."
        parts.append(f"{head} I {_join(listed)}.")
    if declined:
        parts.append(f"{_count(declined, 'request')} {'was' if declined == 1 else 'were'} declined or blocked.")
    return " ".join(parts)


def _join(items: list[str]) -> str:
    if len(items) <= 1:
        return "".join(items)
    return ", ".join(items[:-1]) + " and " + items[-1]
