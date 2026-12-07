"""The call card's message (#1358): what the face's web/call-card.js shows for a call ARVEX is on.

`clean_call` is the backend's half of the card's checks: the same stages, outcomes and limits as `clean()` in
web/call-card.js, so the hub never keeps or sends a card the face would refuse, and never more text than it shows.
Every `call` message carries the whole card ({id, who, goal, stage, summary?, outcome?, lines?}) or {hide: true}.
"""
from __future__ import annotations

import re

STAGES = ("dialing", "on_call", "ended", "redial", "booked")
ACTIVE = ("dialing", "on_call", "redial")  # a call is going on: the face shows HANG UP
OUTCOMES = ("booked", "call_back_needed")
MAX_WHO = 60
MAX_GOAL = 120
MAX_SUMMARY = 160
MAX_LINES = 6
MAX_LABEL = 16
MAX_LINE = 160
MAX_ID = 32
_ID = re.compile(r"^[A-Za-z0-9_-]+$")


def _text(value: object, limit: int) -> str:
    return value.strip()[:limit] if isinstance(value, str) else ""


def clean_call(card: object) -> dict | None:
    """The card as the face will show it, or None when it can't be shown (not a dict, no who, unknown stage)."""
    if not isinstance(card, dict):
        return None
    who = _text(card.get("who"), MAX_WHO)
    stage = card.get("stage")
    if not who or stage not in STAGES:
        return None
    outcome = card.get("outcome") if card.get("outcome") in OUTCOMES else None
    if stage == "booked":
        outcome = "booked"
    lines = []
    for line in card.get("lines") or []:
        if isinstance(line, (list, tuple)) and len(line) == 2 and all(isinstance(x, str) for x in line):
            lines.append([line[0][:MAX_LABEL], line[1][:MAX_LINE]])
    raw_id = card.get("id")
    call_id = raw_id if isinstance(raw_id, str) and len(raw_id) <= MAX_ID and _ID.match(raw_id) else ""
    clean = {"id": call_id, "who": who, "goal": _text(card.get("goal"), MAX_GOAL), "stage": stage}
    summary = _text(card.get("summary"), MAX_SUMMARY)
    if summary:
        clean["summary"] = summary
    if outcome:
        clean["outcome"] = outcome
    if lines:
        clean["lines"] = lines[-MAX_LINES:]
    return clean


def is_active(card: dict | None) -> bool:
    """True while the call on the card is going on (dialing, on the call, redial)."""
    return bool(card) and card.get("stage") in ACTIVE
