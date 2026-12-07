"""What ARVEX says about the round-3 platforms (#1090): counts only, never names, amounts or quotes.

Moved out of `platforms.py` (#1735); `from arvex.autopilot.platforms import spoken` still works.
"""

from __future__ import annotations

from .platform_rules import PLATFORMS

_WORDS = ["no", "one", "two", "three", "four", "five", "six", "seven", "eight", "nine", "ten"]
SPOKEN_MAX = 3  # platforms named in one answer


def _and(names: list[str]) -> str:
    return names[0] if len(names) == 1 else ", ".join(names[:-1]) + " and " + names[-1]


def _word(n: int) -> str:
    return _WORDS[n] if 0 <= n <= 10 else str(n)


def _said(n: int, one: str, many: str) -> str:
    return f"{_word(n)} {one if n == 1 else many}"


def spoken(counts: dict[str, dict[str, int]], only: str | None = None) -> str:
    """Today's news per platform, for example "Payhip: one sale. Redbubble: two messages. Two reply drafts
    are waiting for your OK, to paste on Redbubble." Counts only: never names, amounts or quotes."""
    keys = [only] if only is not None else list(PLATFORMS)
    # a draft today for an earlier day's message is news too, so this agrees with the OK queue
    news = [k for k in keys if any(counts.get(k, {}).get(f) for f in ("messages", "sales", "drafts"))]
    if not news:
        where = PLATFORMS[only][2] if only is not None else "the new platforms"
        return f"Nothing new on {where} since this morning."
    lines, waiting, behind = [], [], False
    for key in news[:SPOKEN_MAX]:
        c = counts[key]
        parts = []
        if c.get("sales"):
            parts.append(_said(c["sales"], "sale", "sales"))
        if c.get("messages"):
            part = _said(c["messages"], "message", "messages")
            left = c["messages"] - c.get("drafts", 0)
            if left > 0:
                part += ", no draft yet" if left == c["messages"] else f", {_word(left)} still without a draft"
                behind = True
            parts.append(part)
        if parts:  # drafts only: the waiting line below names the platform
            lines.append(f"{PLATFORMS[key][2]}: {', '.join(parts)}.")
    for key in news:
        if counts[key].get("drafts"):
            waiting.append(key)
    if len(news) > SPOKEN_MAX:
        more = len(news) - SPOKEN_MAX
        lines.append(f"And {_said(more, 'more platform has', 'more platforms have')} news.")
    drafts = sum(counts[k].get("drafts", 0) for k in waiting)
    if drafts:
        verb = "is" if drafts == 1 else "are"
        lines.append(f"{_said(drafts, 'reply draft', 'reply drafts').capitalize()} {verb} waiting for your OK, "
                     f"to paste on {_and([PLATFORMS[k][2] for k in waiting])}.")
    if behind:
        lines.append("I'll try again on the next check.")
    return " ".join(lines)
