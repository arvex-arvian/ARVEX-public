"""Office updates: one poll's GitHub answers to events, without I/O (split from office_updates.py, #1747)."""

from __future__ import annotations

import json
from collections.abc import Callable
from datetime import datetime
from typing import Any

from ..watch.github import FAILED
from ._office_updates_events import (
    _TAG,
    APPROVED_LABEL,
    CHANGES_LABEL,
    MAX_ITEMS,
    PARTS,
    Mode,
    OfficeEvent,
    _iso,
    _number,
    _time,
)
from .office_status import clean_title

# -- one poll, without I/O

def _labels(item: dict) -> set[str]:
    return {lab.get("name") for lab in item.get("labels") or [] if isinstance(lab, dict)}


def _pulls(answer: Any, state: dict[str, Any], seeding: bool, now: datetime) -> list[OfficeEvent]:
    pulls = [p for p in answer if isinstance(p, dict) and _number(p.get("number"))] if isinstance(answer, list) else []
    after = _time(state["merged_after"])
    newest = after
    verdicts: dict[str, str] = dict(state["verdicts"])
    events: list[OfficeEvent] = []
    for pr in pulls:
        number, key = pr["number"], str(pr["number"])
        merged_at = _time(pr.get("merged_at"))
        if merged_at is not None:
            if newest is None or merged_at > newest:
                newest = merged_at
            verdicts.pop(key, None)
            if not seeding and after is not None and merged_at > after:
                events.append(OfficeEvent("merged", number, clean_title(pr.get("title"))))
            continue
        labels = _labels(pr)
        verdict = "changes" if CHANGES_LABEL in labels else "approved" if APPROVED_LABEL in labels else None
        if pr.get("state") != "open" or verdict is None:
            verdicts.pop(key, None)  # closed, or back in review: the next verdict is news again
            continue
        if verdicts.get(key) != verdict:
            verdicts.pop(key, None)
            verdicts[key] = verdict  # newest last, so the cap drops the oldest
            if not seeding:
                events.append(OfficeEvent(verdict, number, clean_title(pr.get("title"))))
    if seeding and newest is None:
        newest = now  # nothing merged on the page yet: only merges from now on count
    state["merged_after"] = _iso(newest) if newest is not None else None
    state["verdicts"] = dict(list(verdicts.items())[-MAX_ITEMS:])
    return events


def _checks(answer: Any, state: dict[str, Any], seeding: bool) -> list[OfficeEvent]:
    runs = answer.get("check_runs") if isinstance(answer, dict) else None
    runs = [r for r in runs or [] if isinstance(r, dict)]
    red = any(r.get("conclusion") in FAILED for r in runs)
    green = bool(runs) and all(r.get("status") == "completed" and r.get("conclusion") not in FAILED for r in runs)
    events: list[OfficeEvent] = []
    if red and not state["main_red"]:
        state["main_red"] = True
        if not seeding:
            events.append(OfficeEvent("main_red", needs_me=True))
    elif green or (seeding and not red):
        state["main_red"] = False  # pending checks on a new push leave it as it was
    return events


def _waiting(answer: Any, state: dict[str, Any], seeding: bool) -> list[OfficeEvent]:
    items = answer.get("items") if isinstance(answer, dict) else None
    issues = [i for i in items or [] if isinstance(i, dict) and _number(i.get("number"))][:MAX_ITEMS]
    told = set(state["waiting"])
    events = [] if seeding else [OfficeEvent("waiting", i["number"], clean_title(i.get("title")), needs_me=True)
                                 for i in issues if i["number"] not in told]
    state["waiting"] = sorted({i["number"] for i in issues})  # a ticket that loses the label can fire again
    return events


def _release(answer: Any, state: dict[str, Any], seeding: bool) -> list[OfficeEvent]:
    found = answer.get("id") if isinstance(answer, dict) else None
    if not _number(found):
        return []  # no release yet (or an answer we can't read): nothing to tell, nothing to forget
    events: list[OfficeEvent] = []
    if found != state["release"] and not seeding:
        tag = answer.get("tag_name")
        m = _TAG.fullmatch(tag) if isinstance(tag, str) else None
        events.append(OfficeEvent("release", tag=m.group(1) if m else ""))
    state["release"] = found
    return events


def collect(answers: dict[str, Any], state: dict[str, Any], mode: Mode,
            now: datetime) -> tuple[list[OfficeEvent], dict[str, Any]]:
    """The events in one poll's GitHub answers, and the new state. Pure: no I/O, `state` is not changed.

    `answers` maps a part ("pulls", "checks", "waiting", "release") to its JSON, or to an exception when
    that call failed; a failed or missing part leaves its state as it was. A part that isn't seeded yet
    records what is there and tells nothing. Needs-me mode drops the events that don't need Dilshan.
    """
    state = json.loads(json.dumps(state))
    events: list[OfficeEvent] = []
    seeded = set(state["seeded"])
    readers: dict[str, Callable[..., list[OfficeEvent]]] = {
        "pulls": lambda a, s, seeding: _pulls(a, s, seeding, now),
        "checks": _checks, "waiting": _waiting, "release": _release}
    for part in PARTS:
        if part not in answers or isinstance(answers[part], BaseException):
            continue
        events += readers[part](answers[part], state, part not in seeded)
        seeded.add(part)
    state["seeded"] = sorted(seeded)
    if mode == "needs_me":
        events = [e for e in events if e.needs_me]
    return events, state
