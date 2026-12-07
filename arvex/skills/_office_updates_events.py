"""Office updates: settings, the event, its spoken lines and the saved state (split from office_updates.py, #1747)."""

from __future__ import annotations

import json
import logging
import os
import re
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any, Literal

from ..watch.github import count_word

log = logging.getLogger("arvex.skills.office_updates")  # one logger name for the skill, as before (#1747)

Mode = Literal["off", "all", "needs_me"]
Kind = Literal["merged", "approved", "changes", "main_red", "waiting", "release"]

POLL_SECONDS = 120.0
MAX_BACKOFF = 1800.0  # seconds: the longest wait after GitHub keeps failing
CALL_TIMEOUT = 2.5  # seconds per call; the calls of one poll run together
NOTIFY_TIMEOUT = 60.0  # the notifier waits for ARVEX to be idle before it speaks
STALE = timedelta(hours=24)  # no good poll for this long: reseed quietly instead of telling old news
PULLS_PAGE = 50
MAX_ITEMS = 100  # entries kept per list in the saved state
MAX_LINES = 3  # more events than this in one poll become one summary line
SAVED_FILE = "office_updates.json"
PARTS = ("pulls", "checks", "waiting", "release")
NEEDS_ME_PARTS = ("checks", "waiting")
APPROVED_LABEL, CHANGES_LABEL = "ready-to-merge", "changes-requested"
_LIMITED = (401, 403, 429)  # no access or rate limited: wait the longest at once

_TAG = re.compile(r"v?(\d+\.\d+\.\d+)")


@dataclass(frozen=True)
class OfficeEvent:
    kind: Kind
    number: int | None = None  # PR or issue number; None for main_red and release
    title: str = ""  # already through clean_title(); "" when unsafe or missing
    tag: str = ""  # release only, "0.4.3", and only when the tag was a plain version
    needs_me: bool = False  # True only for main_red and waiting


# -- the lines

def line(event: OfficeEvent) -> str:
    """The one spoken line for an event: fixed words, a number and at most a cleaned title."""
    end = f": {event.title}." if event.title else "."
    if event.kind == "merged":
        return f"PR {event.number} merged{end}"
    if event.kind == "approved":
        return f"PR {event.number} approved{end}"
    if event.kind == "changes":
        return f"PR {event.number} sent back for changes{end}"
    if event.kind == "main_red":
        return "Checks went red on main."
    if event.kind == "waiting":
        return f"Ticket {event.number} needs you{end}"
    return f"Release {event.tag} is out." if event.tag else "A new release is out."


def _join(parts: list[str]) -> str:
    if len(parts) == 1:
        return parts[0]
    return ", ".join(parts[:-1]) + ", and " + parts[-1]


def _part(kind: Kind, n: int, needs_me_mode: bool) -> str:
    many = count_word(n)
    if kind == "main_red":
        return "red checks on main"
    if kind == "waiting":
        if needs_me_mode:
            return f"{many} ticket" if n == 1 else f"{many} tickets"
        return f"{many} ticket needs you" if n == 1 else f"{many} tickets need you"
    if kind == "changes":
        return f"{many} PR sent back" if n == 1 else f"{many} PRs sent back"
    nouns = {"approved": ("approval", "approvals"), "merged": ("merge", "merges"), "release": ("release", "releases")}
    one, more = nouns[kind]
    return f"{many} {one if n == 1 else more}"


def summary(events: list[OfficeEvent], needs_me_mode: bool = False) -> str:
    """One line for a busy poll, counts only: "Five office updates: one ticket needs you, and four merges." """
    order: tuple[Kind, ...] = ("main_red", "waiting", "changes", "approved", "merged", "release")
    parts = [_part(kind, n, needs_me_mode) for kind in order if (n := sum(e.kind == kind for e in events))]
    total = count_word(len(events))
    total = total[:1].upper() + total[1:]
    head = f"{total} things need you" if needs_me_mode else f"{total} office updates"
    return f"{head}: {_join(parts)}."


# -- the saved state

def fresh_state(mode: Mode = "off") -> dict[str, Any]:
    return {"v": 1, "mode": mode, "seeded": [], "last_ok": None, "merged_after": None,
            "verdicts": {}, "main_red": False, "waiting": [], "release": None}


def _time(value: Any) -> datetime | None:
    if not isinstance(value, str):
        return None
    try:
        when = datetime.fromisoformat(value.replace("Z", "+00:00"))
    except ValueError:
        return None
    return when if when.tzinfo is not None else None


def _iso(when: datetime) -> str:
    return when.astimezone(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def _number(value: Any) -> bool:
    return isinstance(value, int) and not isinstance(value, bool) and value > 0


def check_state(data: Any) -> dict[str, Any] | None:
    """The saved state if every field has the right type and size, else None."""
    state = fresh_state()
    if not isinstance(data, dict) or data.get("v") != 1 or not set(state) <= set(data):
        return None
    seeded, verdicts, waiting = data["seeded"], data["verdicts"], data["waiting"]
    ok = (data["mode"] in ("off", "all", "needs_me")
          and isinstance(seeded, list) and all(isinstance(p, str) and p in PARTS for p in seeded)
          and all(data[key] is None or _time(data[key]) is not None for key in ("last_ok", "merged_after"))
          and isinstance(verdicts, dict) and len(verdicts) <= MAX_ITEMS
          and all(isinstance(k, str) and k.isdigit() and v in ("approved", "changes") for k, v in verdicts.items())
          and isinstance(data["main_red"], bool)
          and isinstance(waiting, list) and len(waiting) <= MAX_ITEMS and all(_number(n) for n in waiting)
          and (data["release"] is None or _number(data["release"])))
    if not ok:
        return None
    state.update({key: data[key] for key in state})
    state["seeded"] = sorted(set(seeded))
    return state


def load_state(path: Path | None) -> dict[str, Any]:
    """The saved state, or a fresh one that is off. A broken file is logged once and never crashes."""
    if path is None or not path.is_file():
        return fresh_state()
    try:
        state = check_state(json.loads(path.read_text(encoding="utf-8")))
    except (OSError, ValueError):
        state = None
    if state is None:
        log.warning("The saved office updates in %s can't be read; they are off.", path.name)
        return fresh_state()
    return state


def save_state(path: Path, text: str) -> None:
    """Write `text` to `path` through a temp file, so a crash never leaves half a file. Raises OSError."""
    tmp = path.with_name(path.name + ".tmp")
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp.write_text(text, encoding="utf-8")
    os.replace(tmp, path)
