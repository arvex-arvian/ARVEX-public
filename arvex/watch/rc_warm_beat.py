"""The keep-warm heartbeat (#1121): its names, the beat itself, its small files and the voice switch.

Split out of `rc_warm.py` (#1765), which re-exports every name here. A beat holds a laptop name from LAPTOPS, a
status from STATUSES, times and a count: never a token, a path or prompt text, and `parse_beat` refuses anything else.
Beat v2 (#1835) adds `answered_at` (the session's last finished reply) and the status `parked`; v1 beats still parse.
"""

from __future__ import annotations

import json
from dataclasses import dataclass, field
from datetime import datetime, timedelta
from pathlib import Path
from typing import Any, Final, Literal

from .office_state import _iso, _time, save_atomic

LAPTOPS: Final = ("DILSHAN", "PRIVATE")  # COMPUTERNAME must be one of these, or the keep-warm script won't run
HUB: Final = "DILSHAN"  # runs ARVEX and its phone server: the other laptops post their beats here
REMOTE: Final = frozenset(set(LAPTOPS) - {HUB})  # the only laptops the beat route accepts
SESSION_TASK: Final = "ARVEX RC session"  # the scheduled task running `claude remote-control`; nothing else is started
KEEPWARM_TASK: Final = "ARVEX RC keep-warm"
BEAT_FILE: Final = "rc_heartbeat.json"  # this laptop's own beat
BEATS_FILE: Final = "rc_beats.json"  # on DILSHAN: the newest beat the other laptops posted
SETTING_FILE: Final = "rc_keepwarm.json"  # the voice switch, {"v": 1, "on": true}; on PRIVATE a copy of DILSHAN's
TIMING_LOG: Final = "rc_timing.log"
ENV_SWITCH: Final = "ARVEX_RC_KEEPWARM"  # "off" in .env always wins
TOKEN_ENV: Final = "ARVEX_RC_BEAT_TOKEN"
URL_ENV: Final = "ARVEX_RC_BEAT_URL"  # on PRIVATE: DILSHAN's phone server, https://<name>.ts.net[:port]

Status = Literal["alive", "restarted", "failed", "parked", "off"]
STATUSES: Final = ("alive", "restarted", "failed", "parked", "off")
GONE: Final = frozenset({"restarted", "failed"})  # the session task isn't running, or isn't proven running yet
DOWN: Final = GONE | {"parked"}  # one drop: `since` keeps the time it was first seen gone, `fails` counts on
# alive: running; start: start a gone session; wait: gone, backing off; off: keep-warm off. #1835: refresh: running
# but idle too long, so end it and start it again; hold: idle, but refreshes failed twice, backing off
Action = Literal["alive", "start", "wait", "off", "refresh", "hold"]

STALE_AFTER: Final = timedelta(minutes=5)  # an older beat means the check itself stopped: "can't tell"
FUTURE_SLACK: Final = timedelta(minutes=5)  # a beat this far ahead of DILSHAN's clock is refused
FAILS_TO_TELL: Final = 2  # failed restarts in a row before the push, and before the backoff
BACKOFF: Final = timedelta(minutes=10)  # after FAILS_TO_TELL fails: one try this often, so a broken login can't hammer
MAX_BEAT_BYTES: Final = 512
MAX_FAILS: Final = 100_000
BEAT_GAP: Final = 10.0  # seconds between two posted beats; the script posts once a minute
IDLE_ENV: Final = "ARVEX_RC_IDLE_MIN"
IDLE_AFTER: Final = timedelta(minutes=40)  # an idle session is ended and started again after this (#1835)
IDLE_MIN: Final = 15  # ARVEX_RC_IDLE_MIN is kept between these
IDLE_MAX: Final = 120
OPEN_TURN_MAX: Final = timedelta(hours=3)  # a reply taken this long ago and never finished was interrupted

RC_FAILED: Final = "rc_failed"
RC_STALE: Final = "rc_stale"
RC_PARKED: Final = "rc_parked"
_FIELDS: Final = frozenset({"v", "laptop", "at", "status", "fails", "since", "tried"})
_FIELDS_V2: Final = _FIELDS | {"answered_at"}


@dataclass(frozen=True)
class Beat:
    laptop: str
    at: datetime  # when the check ran
    status: Status
    fails: int  # failed restarts in a row
    since: datetime  # alive/off: since when; restarted/failed: when the session was first seen gone
    tried: datetime | None = None  # the last start; kept while it fails, for the backoff
    answered_at: datetime | None = None  # v2: the session's last finished reply (the Stop hook's done_at)
    runner: dict | None = field(default=None, compare=False)  # PRIVATE's runner pause (#1665); never in beat_dict


def _maybe_time(value: Any) -> tuple[bool, datetime | None]:
    """(ok, time) for a field that may be null."""
    if value is None:
        return True, None
    when = _time(value)
    return when is not None, when


def parse_beat(data: Any) -> Beat | None:
    """A v1 or v2 beat if every field is there with the right type and nothing else is, else None. A v1 beat (from a
    laptop that isn't updated yet) has no `answered_at` and can't be `parked`."""
    if not isinstance(data, dict) or type(data.get("v")) is not int:  # not a bool, and not 1.0
        return None
    if (data.get("v"), set(data)) not in ((1, _FIELDS), (2, _FIELDS_V2)):
        return None
    at, since = _time(data["at"]), _time(data["since"])
    tried_ok, tried = _maybe_time(data["tried"])
    answered_ok, answered = _maybe_time(data.get("answered_at"))
    fails = data["fails"]
    statuses = STATUSES if data["v"] == 2 else tuple(s for s in STATUSES if s != "parked")
    if (data["laptop"] not in LAPTOPS or data["status"] not in statuses or at is None or since is None
            or not tried_ok or not answered_ok
            or not isinstance(fails, int) or isinstance(fails, bool) or not 0 <= fails <= MAX_FAILS):
        return None
    return Beat(data["laptop"], at, data["status"], fails, since, tried, answered)


def _iso_or_none(when: datetime | None) -> str | None:
    return None if when is None else _iso(when)


def beat_dict(beat: Beat) -> dict[str, Any]:
    return {"v": 2, "laptop": beat.laptop, "at": _iso(beat.at), "status": beat.status, "fails": beat.fails,
            "since": _iso(beat.since), "tried": _iso_or_none(beat.tried), "answered_at": _iso_or_none(beat.answered_at)}


def _load(path: Path | None) -> Any:
    if path is None:
        return None
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):  # missing or broken: "can't tell", never "fine"
        return None


def read_beat(path: Path | None) -> Beat | None:
    return parse_beat(_load(path))


def read_beats(path: Path | None) -> dict[str, Beat]:
    """The beats other laptops posted, by laptop. A broken entry is left out."""
    data = _load(path)
    beats = data.get("beats") if isinstance(data, dict) and data.get("v") == 1 else None
    if not isinstance(beats, dict):
        return {}
    found = {name: parse_beat(value) for name, value in beats.items()}
    return {name: beat for name, beat in found.items() if beat is not None and beat.laptop == name}


def save_beat(path: Path, beat: Beat) -> None:
    """Raises OSError."""
    save_atomic(path, json.dumps(beat_dict(beat)))


# -- the switch

def env_off(value: str | None) -> bool:
    return (value or "").strip().lower() == "off"


def read_setting(path: Path | None) -> bool | None:
    """The voice switch, or None when it was never set (or the file is broken)."""
    data = _load(path)
    if isinstance(data, dict) and data.get("v") == 1 and isinstance(data.get("on"), bool):
        return data["on"]
    return None


def save_setting(path: Path, on: bool) -> None:
    """Raises OSError."""
    save_atomic(path, json.dumps({"v": 1, "on": on}))


def keepwarm_on(env_value: str | None, setting: Path | None) -> bool:
    """`ARVEX_RC_KEEPWARM=off` always wins, then the voice switch, then on."""
    return not env_off(env_value) and read_setting(setting) is not False


def idle_after(env_value: str | None) -> timedelta:
    """`ARVEX_RC_IDLE_MIN` in whole minutes, kept between IDLE_MIN and IDLE_MAX. Blank or not a number: IDLE_AFTER."""
    try:
        minutes = int((env_value or "").strip())
    except ValueError:
        return IDLE_AFTER
    return timedelta(minutes=min(max(minutes, IDLE_MIN), IDLE_MAX))
