"""Keep each laptop's Claude Remote Control session warm (#1121): the heartbeat, the restart rule, the alarm's checks
and the spoken answer. Pure functions, apart from reading and writing the small files named below.

A plain script on each laptop (`scripts/rc_keepwarm.py`, every minute) starts the fixed scheduled task SESSION_TASK
when it isn't running, and writes a heartbeat to `data/rc_heartbeat.json`: when, alive/restarted/failed/off, the
failures in a row and since when. PRIVATE also posts its beat to DILSHAN's phone server (`BeatInbox`, one route on
the existing server, its own token), and DILSHAN keeps the newest one in `data/rc_beats.json`. The reply carries the
voice switch back ("on"/"off"), so PRIVATE never listens on any port.

A beat holds a laptop name from LAPTOPS, a status from STATUSES, times and a count: never a token, a path or prompt
text, and `parse_beat` refuses anything else.

Split (#1765): the names, the beat and its files are in `rc_warm_beat.py`, the alarm checks and spoken answer in
`rc_warm_text.py`, the beat route in `rc_warm_inbox.py`. All are re-exported here, so `rc_warm.<name>` keeps working.
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from datetime import datetime, timedelta

from .office_state import _time
from .rc_warm_beat import (
    BACKOFF,
    BEAT_FILE,
    BEAT_GAP,
    BEATS_FILE,
    DOWN,
    ENV_SWITCH,
    FAILS_TO_TELL,
    FUTURE_SLACK,
    GONE,
    HUB,
    IDLE_AFTER,
    IDLE_ENV,
    IDLE_MAX,
    IDLE_MIN,
    KEEPWARM_TASK,
    LAPTOPS,
    MAX_BEAT_BYTES,
    MAX_FAILS,
    OPEN_TURN_MAX,
    RC_FAILED,
    RC_PARKED,
    RC_STALE,
    REMOTE,
    SESSION_TASK,
    SETTING_FILE,
    STALE_AFTER,
    STATUSES,
    TIMING_LOG,
    TOKEN_ENV,
    URL_ENV,
    Action,
    Beat,
    Status,
    beat_dict,
    env_off,
    idle_after,
    keepwarm_on,
    parse_beat,
    read_beat,
    read_beats,
    read_setting,
    save_beat,
    save_setting,
)
from .rc_warm_inbox import BeatInbox
from .rc_warm_text import RC_IDS, rc_results, rc_text, say_one, say_ready

__all__ = ["BACKOFF", "BEAT_FILE", "BEAT_GAP", "BEATS_FILE", "DOWN", "ENV_SWITCH", "FAILS_TO_TELL", "FUTURE_SLACK",
           "GONE", "HUB", "IDLE_AFTER", "IDLE_ENV", "IDLE_MAX", "IDLE_MIN", "KEEPWARM_TASK", "LAPTOPS",
           "MAX_BEAT_BYTES", "MAX_FAILS", "OPEN_TURN_MAX", "RC_FAILED", "RC_IDS", "RC_PARKED", "RC_STALE", "REMOTE",
           "SESSION_TASK", "SETTING_FILE", "STALE_AFTER", "STATUSES", "TIMING_LOG", "TOKEN_ENV", "URL_ENV", "Action",
           "Beat", "BeatInbox", "Status", "Turns", "beat_dict", "decide", "env_off", "idle_after", "idle_since",
           "keepwarm_on", "next_beat", "parse_beat", "rc_results", "rc_text", "read_beat", "read_beats",
           "read_setting", "read_turns", "save_beat", "save_setting", "say_one", "say_ready", "turn_open"]


# -- the idle rule (#1835): the app parks a session nobody used for a while, while its task still shows Running

_LINE = re.compile(r"(rc_timing|rc_restart) laptop=([A-Za-z0-9-]{1,15}) (accepted_at|done_at|at)=(\S+)( took_s=)?")


@dataclass(frozen=True)
class Turns:
    """The newest times in `rc_timing.log` for one laptop. Times only: the log never holds a prompt."""

    accepted: datetime | None = None  # the session took a prompt (UserPromptSubmit hook)
    done: datetime | None = None  # the session finished a reply (Stop hook)
    restarted: datetime | None = None  # keep-warm started the session and saw it running


def _newest(a: datetime | None, b: datetime | None) -> datetime | None:
    return b if a is None or (b is not None and b > a) else a


def read_turns(log_tail: str, laptop: str, now: datetime) -> Turns:
    """This laptop's newest prompt taken, reply finished and good restart. Other lines, other laptops, broken times
    and times more than FUTURE_SLACK ahead (a clock that jumped) are left out."""
    accepted = done = restarted = None
    for found in _LINE.finditer(log_tail):
        kind, name, field, value, took = found.groups()
        when = _time(value)
        if name != laptop or when is None or when - now >= FUTURE_SLACK:
            continue
        if kind == "rc_timing" and field == "accepted_at":
            accepted = _newest(accepted, when)
        elif kind == "rc_timing" and field == "done_at":
            done = _newest(done, when)
        elif kind == "rc_restart" and field == "at" and took:
            restarted = _newest(restarted, when)
    return Turns(accepted, done, restarted)


def turn_open(turns: Turns, now: datetime) -> bool:
    """A prompt was taken and its reply isn't finished (and the session wasn't restarted since). The Stop hook doesn't
    run when Dilshan interrupts a reply, so one taken over OPEN_TURN_MAX ago counts as closed."""
    if turns.accepted is None or now - turns.accepted >= OPEN_TURN_MAX:
        return False
    closed = _newest(turns.done, turns.restarted)
    return closed is None or turns.accepted > closed


def idle_since(turns: Turns, now: datetime, last: Beat | None = None) -> datetime | None:
    """Since when the session has done nothing: its newest prompt, reply or good restart. None: a reply is still being
    written, or no hook line was logged yet, so nothing shows the hooks fire and a reply could be running unseen
    (never refresh on no evidence). The last beat's good start counts too, so a restart line the log lost can't bring
    a refresh every minute."""
    if turn_open(turns, now) or (turns.accepted is None and turns.done is None):
        return None
    idle = _newest(_newest(turns.accepted, turns.done), turns.restarted)
    if idle is not None and last is not None and last.status in ("alive", "restarted"):
        idle = _newest(idle, last.since if last.status == "alive" else last.tried)
    return idle


# -- the restart rule

def _fails_before(last: Beat | None) -> int:
    """Failed restarts in a row before this run, when the session isn't running now or is parked. A start only counts
    as good once the next run finds the session still running: a `restarted` session that is gone again failed too
    (an expired login starts, shows Running for a moment and exits)."""
    if last is None or last.status not in DOWN:
        return 0
    return last.fails + (1 if last.status == "restarted" else 0)


def _backing_off(last: Beat | None, now: datetime) -> bool:
    return (last is not None and _fails_before(last) >= FAILS_TO_TELL and last.tried is not None
            and timedelta(0) <= now - last.tried < BACKOFF)


def decide(running: bool, last: Beat | None, now: datetime, enabled: bool, idle: datetime | None = None,
           idle_for: timedelta = IDLE_AFTER) -> Action:
    """What one run does. `running` False also covers a query that failed: starting a task that is running is
    harmless, and a task that isn't there fails to start, which is told. `idle`: `idle_since` for a running session,
    which is ended and started again once it has done nothing for `idle_for` (#1835)."""
    if not enabled:
        return "off"
    if running:
        if idle is None or now - idle < idle_for:
            return "alive"
        return "hold" if _backing_off(last, now) else "refresh"
    return "wait" if _backing_off(last, now) else "start"


def next_beat(laptop: str, last: Beat | None, now: datetime, action: Action, came_up: bool = False,
              answered: datetime | None = None) -> Beat:
    """The beat this run writes. `came_up`: after a start or refresh, the session task was seen running. A refresh
    that didn't bring it back is `parked`. `fails` only goes back to 0 when a run finds the session running and not
    idle (alive) or keep-warm is off, or a try brings a parked session back: failed refreshes are not failed starts,
    so they must never turn the `restarted` beat into an urgent "couldn't be restarted". `answered`: the session's
    last finished reply."""
    status: Status
    if action in ("start", "refresh"):
        status = "restarted" if came_up else ("parked" if action == "refresh" else "failed")
    elif action == "wait":
        status = "failed"
    elif action == "hold":
        status = "parked"
    else:
        status = action
    same = last is not None and (last.status == status or (last.status in DOWN and status in DOWN))
    since = last.since if same and last is not None else now
    if status in DOWN:
        tried_now = action in ("start", "refresh")
        back = came_up and last is not None and last.status == "parked"
        fails = 0 if back else _fails_before(last) + (1 if tried_now and not came_up else 0)
        tried = now if tried_now else (last.tried if last is not None else None)
        return Beat(laptop, now, status, min(fails, MAX_FAILS), since, tried, answered)
    return Beat(laptop, now, status, 0, since, None, answered)
