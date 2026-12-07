"""The office's local check (#1378): its push, in fixed words. Never a value from the settings file.

Split out of `local_checks.py` (#1765), which re-exports `local_text`.
"""

from __future__ import annotations

from collections.abc import Iterable

from .local_checks_base import (
    FEED,
    FEED_STALE,
    HQ_STALE,
    MAX_NAMES,
    RUNNER_UNSEEN_AFTER,
    SETTINGS_INVALID,
    SETTINGS_KEYS_MISSING,
    _minutes,
    missing_keys,
)
from .office_checks import Problem

# -- the push

def _names(names: Iterable[str]) -> str:
    names = sorted(names)
    shown = ", ".join(names[:MAX_NAMES])
    return f"{shown} and {len(names) - MAX_NAMES} more" if len(names) > MAX_NAMES else shown


def _what(key: str) -> str:
    return "the bug watch feed" if key == FEED else f"runner {key}"


def local_text(problems: list[Problem], recovered: list[str]) -> str:
    """One push for a local check, in fixed words: what is wrong, then what cleared. Never a value from the file."""
    lines = []
    for p in problems:
        if p.id == SETTINGS_INVALID:
            lines.append("The office settings file is not valid JSON. Rules in it may not apply until it is fixed.")
        if p.id == SETTINGS_KEYS_MISSING:
            lines.append(f"The office settings file is missing: {', '.join(missing_keys(p.count))}.")
        if p.id == FEED_STALE:
            lines.append(f"The bug watch feed has not written for {p.count} minutes.")
        if p.id == HQ_STALE:
            lines.append(f"HQ data is {p.count} minutes old: the dashboard refresh is late or stuck." if p.count else
                         "HQ data is missing: the dashboard refresh hasn't written data.json.")
    if found := [p.id.split(":", 1)[1] for p in problems if p.id.startswith("runner_unseen:")]:
        lines.append(f"Runners not seen for over {_minutes(RUNNER_UNSEEN_AFTER)} minutes: {_names(found)}.")
    if found := [p.id.split(":", 1)[1] for p in problems if p.id.startswith("restart_failed:")]:
        lines.append(f"Couldn't restart: {_names(_what(k) for k in found)}. Start it by hand.")
    if SETTINGS_INVALID in recovered:
        lines.append("Back to normal: the office settings file is valid again.")
    if SETTINGS_KEYS_MISSING in recovered:
        lines.append("Back to normal: the office settings file has all its sections.")
    if FEED_STALE in recovered:
        lines.append("Back to normal: the bug watch feed is writing again.")
    if HQ_STALE in recovered:
        lines.append("Back to normal: HQ data is fresh again.")
    if found := [cid.split(":", 1)[1] for cid in recovered if cid.startswith("runner_unseen:")]:
        lines.append(f"Back to normal: runners seen again: {_names(found)}.")
    if found := [cid.split(":", 1)[1] for cid in recovered if cid.startswith("restart_failed:")]:
        lines.append(f"Back to normal: running again: {_names(_what(k) for k in found)}.")
    return " ".join(lines)
