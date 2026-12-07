"""The office alarm's push and save (moved out of scripts/office_alarm.py in #1772).

The ntfy topic, URL and token come from .env (ARVEX_NTFY_*). They are never printed, logged or put in the push:
the output is check ids and "sent"/"skipped" only.
scripts/office_alarm.py re-exports every name here, so `from scripts.office_alarm import ...` keeps working.
"""

from __future__ import annotations

import json
import os
import sys
from collections.abc import Callable
from pathlib import Path
from typing import Any

import aiohttp

from arvex.notify import Urgency
from arvex.notify.channels import NtfyChannel
from arvex.watch.office_checks import Problem
from arvex.watch.office_state import save_atomic

sys.path.append(str(Path(__file__).resolve().parent / "office-pc"))
import office_push  # noqa: E402  (the office thread link and the sent log, #2306)

NTFY_TIMEOUT = 5.0


async def _tell(state_path: Path, state: dict[str, Any], new: dict[str, Any], tell: list[Problem],
                recovered: list[str], summary: str, text_of: Callable[[list[Problem], list[str]], str],
                channel: NtfyChannel | None, dry_run: bool) -> str:
    """Push what this run found, at most once, and save. Returns the line to print. Problems and what is back to
    normal go in two pushes, never one (#2353: "stuck" and "back to normal" in one line read as both at once)."""
    if not (tell or recovered):
        _save(state_path, new, dry_run)
        return f"{summary}; push: none needed"
    parts = [(t, r) for t, r in ((tell, []), ([], recovered)) if t or r]
    if dry_run:
        return f"{summary}; push: dry run, would send: {' | '.join(text_of(t, r) for t, r in parts)}"
    unsent_tell, unsent_back = [], []
    for part_tell, part_back in parts:
        text, urgent = text_of(part_tell, part_back), any(p.urgent for p in part_tell)
        if not text:
            continue  # nothing to say (an id with no text): no empty push
        sent = channel is not None and channel.configured and await channel.send(
            text, Urgency.URGENT if urgent else Urgency.NORMAL)
        if sent:
            office_push.log_sent("office_alarm", "ARVEX alert" if urgent else "ARVEX", text,
                                 (os.environ.get("ARVEX_NTFY_TOPIC", ""), os.environ.get("ARVEX_NTFY_TOKEN", "")))
        else:
            unsent_tell += [p.id for p in part_tell]
            unsent_back += part_back
    if not (unsent_tell or unsent_back):
        _save(state_path, new, dry_run)
        return f"{summary}; push: sent"
    _save(state_path, _unsent(state, new, unsent_tell, unsent_back), dry_run)  # tell it again on the next run
    if len(unsent_tell) + len(unsent_back) < len(tell) + len(recovered):
        return f"{summary}; push: sent in part, the rest is tried again (ntfy didn't take it)"
    return f"{summary}; push: skipped (ntfy didn't take it or isn't set up)"


def _unsent(old: dict[str, Any], new: dict[str, Any], told: list[str], recovered: list[str]) -> dict[str, Any]:
    """The new state with this run's tellings undone, so a push that didn't go out is tried again."""
    new = json.loads(json.dumps(new))
    # so the hourly self-check doesn't wait an hour to try again; after a part-sent run this only brings it sooner
    new["last_run"] = old["last_run"]
    for cid in told:
        new["problems"][cid]["told"] = old["problems"].get(cid, {}).get("told")
    for cid in recovered:
        new["problems"][cid] = old["problems"][cid]
        new["cooldown"].pop(cid, None)
    return new


def _save(path: Path, state: dict[str, Any], dry_run: bool) -> None:
    if dry_run:
        return
    try:
        save_atomic(path, json.dumps(state))
    except OSError:
        print("Couldn't save the alarm's state")  # a missed save only repeats a push later


def _ntfy() -> NtfyChannel | None:
    topic = os.environ.get("ARVEX_NTFY_TOPIC", "").strip()
    if not topic:
        return None
    return NtfyChannel(topic, os.environ.get("ARVEX_NTFY_URL", "").strip(),
                       os.environ.get("ARVEX_NTFY_TOKEN", "").strip(),
                       session_factory=lambda: aiohttp.ClientSession(timeout=aiohttp.ClientTimeout(total=NTFY_TIMEOUT)),
                       click=office_push.thread_url())
