"""The office checks' spoken lines (#1022), split out of `office_checks` (#1709), which re-exports them."""

from __future__ import annotations

from typing import Final

from .github import count_word
from .office_checks_facts import CHECK_IDS, MERGES_SLOW_WINDOW_HOURS, Problem

# -- the lines (conversation-designer, #1022): fixed words and one number

def _cap(text: str) -> str:
    return text[:1].upper() + text[1:]


_WINDOW_WORD: Final = count_word(MERGES_SLOW_WINDOW_HOURS)


def line(p: Problem) -> str:
    n = max(0, p.count)
    if p.id == "merges_stopped":
        if n >= 120:
            return f"The office is stuck: nothing merged for {count_word(n // 60)} hours."
        return f"The office is stuck: nothing merged for {n} minute{'' if n == 1 else 's'}."
    if p.id == "merges_slow":
        if p.idle:
            if n >= 120:
                return f"The office has slowed down: nothing merged for {count_word(n // 60)} hours."
            return f"The office has slowed down: nothing merged for {n} minute{'' if n == 1 else 's'}."
        if n == 0:
            return f"The office has slowed down: nothing merged in the last {_WINDOW_WORD} hours."
        return (f"The office has slowed down: {count_word(n)} merge{'' if n == 1 else 's'} "
                f"in the last {_WINDOW_WORD} hours.")
    left_out = f" (unrunnable: {p.unrunnable})" if p.unrunnable > 0 else ""
    if p.id == "queue_long":
        return f"The test queue is long: {count_word(n)} job{'' if n == 1 else 's'} waiting{left_out}."
    if p.id == "queue_stuck":
        return f"The test queue is stuck: one job has waited {n} minute{'' if n == 1 else 's'}{left_out}."
    if p.id == "approved_unmerged":
        return "One approved PR hasn't merged." if n == 1 else f"{_cap(count_word(n))} approved PRs haven't merged."
    if p.id == "pr_conflicts":
        return "One PR clashes with main." if n == 1 else f"{_cap(count_word(n))} PRs clash with main."
    return "A test runner is offline." if n == 1 else f"{_cap(count_word(n))} test runners are offline."


MAX_LINES: Final = 3


def alert_text(problems: list[Problem]) -> str:
    """One alert for a poll: urgent lines first, at most MAX_LINES, the rest as "And two more office problems." """
    ordered = sorted(problems, key=lambda p: CHECK_IDS.index(p.id))
    lines = [line(p) for p in ordered[:MAX_LINES]]
    more = len(ordered) - MAX_LINES
    if more == 1:
        lines.append("And one more office problem.")
    elif more > 1:
        lines.append(f"And {count_word(more)} more office problems.")
    return " ".join(lines)
