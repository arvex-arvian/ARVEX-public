"""What the office alerts remember, and when they tell (#1022, #1152). Pure apart from reading and writing files.

Shared by the skill inside ARVEX (`arvex/skills/office_alerts.py`) and the standalone office alarm
(`scripts/office_alarm.py`), so the once-an-hour rule and the saved file live in one place. Check ids and times
only: never Gitea text. Nothing here imports the rest of ARVEX, so the alarm script stays light.
"""

from __future__ import annotations

import json
import logging
import os
from collections.abc import Container, Iterable, Mapping
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any, Literal

from .office_checks import CHECK_IDS, TELL_AFTER, UNKNOWN, Problem

log = logging.getLogger(__name__)

Mode = Literal["all", "urgent", "off"]

REPEAT_AFTER = timedelta(hours=1)  # one alert per problem per hour at most
TELL_ONCE = timedelta.max  # as `repeat_after`: one alert for as long as the problem lasts (#1246)


def fresh_state(mode: Mode = "all") -> dict[str, Any]:
    return {"v": 1, "mode": mode, "problems": {}, "last_ok": None}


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


def check_state(data: Any) -> dict[str, Any] | None:
    """The saved state if every field has the right type, else None."""
    if not isinstance(data, dict) or data.get("v") != 1 or set(data) != set(fresh_state()):
        return None
    problems = data["problems"]
    ok = (data["mode"] in ("all", "urgent", "off")
          and (data["last_ok"] is None or _time(data["last_ok"]) is not None)
          and isinstance(problems, dict)
          and all(cid in CHECK_IDS and isinstance(entry, dict) and set(entry) == {"since", "told"}
                  and _time(entry["since"]) is not None
                  and (entry["told"] is None or _time(entry["told"]) is not None)
                  for cid, entry in problems.items()))
    if not ok:
        return None
    return {"v": 1, "mode": data["mode"], "last_ok": data["last_ok"],
            "problems": {cid: dict(entry) for cid, entry in problems.items()}}


def load_state(path: Path | None) -> dict[str, Any]:
    """The saved state, or a fresh one that is on. A broken file is logged once and never crashes."""
    if path is None or not path.is_file():
        return fresh_state()
    try:
        state = check_state(json.loads(path.read_text(encoding="utf-8")))
    except (OSError, ValueError):
        state = None
    if state is None:
        log.warning("The saved office alerts in %s can't be read; starting afresh with them on.", path.name)
        return fresh_state()
    return state


def fresh_alarm_state() -> dict[str, Any]:
    return {"v": 1, "problems": {}, "cooldown": {}, "last_run": None}


def check_alarm_state(data: Any, ids: Container[str], counts: Iterable[str] = ()) -> dict[str, Any] | None:
    """The alarm's own saved state if every field has the right type, else None. Check ids and times only, and the
    whole numbers named in `counts` (each optional, 0 when missing)."""
    counts = frozenset(counts)
    if not isinstance(data, dict) or data.get("v") != 1 or not set(fresh_alarm_state()) <= set(data) \
            or not set(data) - set(fresh_alarm_state()) <= counts:
        return None
    problems, cooldown = data["problems"], data["cooldown"]
    ok = (isinstance(problems, dict) and isinstance(cooldown, dict)
          and all(type(data.get(c, 0)) is int and data.get(c, 0) >= 0 for c in counts)
          and (data["last_run"] is None or _time(data["last_run"]) is not None)
          and all(cid in ids and isinstance(e, dict) and set(e) == {"since", "told"} and _time(e["since"]) is not None
                  and (e["told"] is None or _time(e["told"]) is not None) for cid, e in problems.items())
          and all(cid in ids and _time(t) is not None for cid, t in cooldown.items()))
    if not ok:
        return None
    return {"v": 1, "last_run": data["last_run"], "cooldown": dict(cooldown),
            "problems": {cid: dict(e) for cid, e in problems.items()}, **{c: data[c] for c in counts if c in data}}


def load_alarm_state(path: Path, ids: Container[str], counts: Iterable[str] = ()) -> dict[str, Any]:
    """The alarm's saved state, or a fresh one. A broken file is logged once and never crashes the run."""
    if not path.is_file():
        return fresh_alarm_state()
    try:
        state = check_alarm_state(json.loads(path.read_text(encoding="utf-8")), ids, counts)
    except (OSError, ValueError):
        state = None
    if state is None:
        log.warning("The saved office alarm in %s can't be read; starting afresh.", path.name)
        return fresh_alarm_state()
    return state


def save_atomic(path: Path, text: str) -> None:
    """Write `text` to `path` through a temp file, so a crash never leaves half a file. Raises OSError."""
    tmp = path.with_name(path.name + ".tmp")
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp.write_text(text, encoding="utf-8")
    os.replace(tmp, path)


def decide_recovering(results: Mapping[str, Any], state: dict[str, Any], mode: Mode, now: datetime, quiet: bool,
                      recover: bool = False, tell_after: Mapping[str, timedelta] = TELL_AFTER,
                      always: Iterable[str] = (), repeat_after: timedelta = REPEAT_AFTER,
                      ) -> tuple[list[Problem], list[str], dict[str, Any]]:
    """The problems to tell now, the ids that cleared after being told, and the new state. Pure: `state` is not
    changed.

    UNKNOWN leaves a check's entry as it was. A problem is told when the mode allows it (`always` ids even in
    "off"), it has lasted its `tell_after`, and it wasn't told in the last hour (`repeat_after`; TELL_ONCE for never
    again while it lasts). A normal problem already told isn't repeated in quiet hours: the notifier would only pile
    up copies for the morning.

    A check that is None (cleared) is forgotten without a word, but only once it wasn't told in the last hour, so
    a problem that flaps is still told once an hour at most. With `recover`, a cleared problem that was told in
    this episode is returned once in the second list instead, and its told time moves to `state["cooldown"]` for
    the hour. A problem that trips again inside that hour starts a new entry with `told` None: the cooldown keeps
    it from being told again, and since it was never told this time, clearing it says nothing either.
    """
    state = json.loads(json.dumps(state))
    problems: dict[str, dict[str, Any]] = state["problems"]
    cooldown: dict[str, str] = state.get("cooldown", {})
    for cid in [c for c, t in cooldown.items() if (when := _time(t)) is None or now - when >= REPEAT_AFTER]:
        del cooldown[cid]
    always = frozenset(always)
    tell: list[Problem] = []
    recovered: list[str] = []
    for cid, result in results.items():
        if result is UNKNOWN:
            continue
        if not isinstance(result, Problem):
            entry = problems.get(cid)
            if recover and entry is not None:
                del problems[cid]
                if entry["told"] is not None:
                    recovered.append(cid)
                    cooldown[cid] = entry["told"]
                continue
            told = _time(entry["told"]) if entry is not None else None
            if entry is not None and (told is None or now - told >= REPEAT_AFTER):
                del problems[cid]
            continue
        entry = problems.setdefault(cid, {"since": _iso(now), "told": None})
        if (mode == "off" and cid not in always) or (mode == "urgent" and not result.urgent):
            continue
        since = _time(entry["since"])
        if since is not None and now - since < tell_after.get(cid, timedelta(0)):
            continue  # not lasted long enough yet (a runner offline for under five minutes)
        told = _time(entry["told"]) or _time(cooldown.get(cid))  # this episode, or the one that cleared
        if told is not None and (now - told < repeat_after or (quiet and not result.urgent)):
            continue
        entry["told"] = _iso(now)
        tell.append(result)
    if recover:
        state["cooldown"] = cooldown
    return tell, recovered, state


def decide(results: dict[str, Any], state: dict[str, Any], mode: Mode, now: datetime,
           quiet: bool) -> tuple[list[Problem], dict[str, Any]]:
    """The skill's rule: the problems to tell now, and the new state (no recovery lines)."""
    tell, _, new = decide_recovering(results, state, mode, now, quiet)
    return tell, new
