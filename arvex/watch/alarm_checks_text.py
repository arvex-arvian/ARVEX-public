"""The office alarm's push (#1152): fixed words and at most one number, like `office_checks.line`.

Split out of `alarm_checks.py` (#1765), which re-exports every name here.
"""

from __future__ import annotations

from typing import Final

from .alarm_checks_base import ALARM_IDS
from .alarm_checks_ci import CI_BACK, CI_IDS, ci_line
from .github import count_word
from .office_checks import CHECK_IDS, Problem
from .office_checks import line as office_line

# -- the lines: fixed words and one number

def _plural(n: int, word: str) -> str:
    return f"{n} {word}{'' if n == 1 else 's'}"


def line(p: Problem) -> str:
    n = max(0, p.count)
    if p.id == "gitea_down":
        return "Gitea has stopped answering."
    if p.id == "host_unreachable":
        return "DILSHAN or its Gitea can't be reached."
    if p.id == "office_paused":
        return "The office is paused."
    if p.id == "autopilot_off":
        return "Office autopilot is off."
    if p.id == "office_idle":
        return f"The office has stopped: no job has started for {_plural(n, 'minute')} while tickets wait."
    if p.id == "fast_runner_offline":
        who = f" ({p.names[0]})" if p.names else ""
        return f"The fast-lane runner{who} is offline, so approvals and merges can't run."
    if p.id == "runner_idle":
        return "A test runner is idle while jobs wait." if n == 1 else (
            f"{count_word(n).capitalize()} test runners are idle while jobs wait.")
    if p.id == "merge_log_stale":
        return f"The merge helper's log hasn't changed for {_plural(n, 'minute')}."
    if p.id == "queue_wait":
        who = ": " + ", ".join(p.names) if p.names else ""
        return f"A job has waited {_plural(n, 'minute')} for a runner{who}."
    if p.id in CI_IDS:
        return ci_line(p)
    return office_line(p)


_BACK = {
    "gitea_down": "Gitea is answering again.",
    "host_unreachable": "DILSHAN is answering again.",
    "office_paused": "the office is running again.",
    "autopilot_off": "office autopilot is on again.",
    "office_idle": "office jobs are starting again.",
    "fast_runner_offline": "the fast-lane runner is online again.",
    "runner_idle": "the test runners are busy again.",
    "merge_log_stale": "the merge helper is writing its log again.",
    "queue_wait": "jobs are getting a runner quickly again.",
    "merges_stopped": "merges are flowing again.",
    "merges_slow": "merges are back to their usual pace.",
    "queue_long": "the test queue is short again.",
    "queue_stuck": "the test queue is moving again.",
    "approved_unmerged": "approved PRs are merging again.",
    "pr_conflicts": "PRs no longer clash with main.",
    "runner_offline": "the test runners are back online.",
    **CI_BACK,
}

MAX_LINES: Final = 4


def alarm_text(problems: list[Problem], recovered: list[str]) -> str:
    """One push for a run: problems first (urgent first), then what recovered, at most MAX_LINES lines."""
    order = [*CHECK_IDS, *ALARM_IDS]
    ordered = sorted(problems, key=lambda p: (not p.urgent, order.index(p.id) if p.id in order else len(order)))
    lines = [line(p) for p in ordered]
    lines += [f"Back to normal: {_BACK[cid]}" for cid in recovered if cid in _BACK]
    more = len(lines) - MAX_LINES
    lines = lines[:MAX_LINES]
    if more > 0:
        lines.append("And one more." if more == 1 else f"And {count_word(more)} more.")
    return " ".join(lines)
