"""Auto bug tickets' state file and Gitea reads (#1506), moved out of auto_bug_tickets.py (#1778).

auto_bug_tickets.py re-exports every name here.
"""
from __future__ import annotations

import json
import pathlib
from collections.abc import Callable
from datetime import datetime
from typing import Any

Call = Callable[..., Any]


def _closed_at(issue: dict) -> float:
    try:
        return datetime.fromisoformat(str(issue.get("closed_at")).replace("Z", "+00:00")).timestamp()
    except ValueError:
        return 0.0  # no time: anything seen counts as after the close


def _open_bug_titles(call: Call) -> dict[str, int]:
    out: dict[str, int] = {}
    for page in range(1, 41):
        batch = call("GET", f"/issues?state=open&type=issues&labels=bug&limit=50&page={page}")
        for i in batch:
            out.setdefault(i["title"], i["number"])
        if len(batch) < 50:
            break
    return out


def _load_state(state_file: pathlib.Path, log: Callable[[str], None]) -> dict:
    if not state_file.exists():
        return {}
    try:
        state = json.loads(state_file.read_text(encoding="utf-8"))
        if not isinstance(state, dict):
            raise ValueError("not an object")
        return state
    except (OSError, ValueError) as exc:
        log(f"AUTO BUG state file unreadable ({type(exc).__name__}), starting fresh: {state_file}")
        return {}


def _save_state(state_file: pathlib.Path, state: dict, log: Callable[[str], None], dry_run: bool) -> None:
    if dry_run:
        return
    try:
        state_file.write_text(json.dumps(state), encoding="utf-8")
    except OSError as exc:
        log(f"AUTO BUG couldn't save the state file {state_file} ({type(exc).__name__})")
