"""Keep this laptop's Claude Remote Control session warm (#1121), so a request from the phone starts at once.

A plain script, no Claude, run every minute by the scheduled task "ARVEX RC keep-warm"
(scripts/install-rc-keepwarm.ps1) and exits. It asks Windows whether the task "ARVEX RC session" is running and, when
it isn't, starts that one fixed task with `schtasks /Run` (never another name, never a command of its own). Then it
writes the heartbeat data/rc_heartbeat.json (arvex/watch/rc_warm.py). On PRIVATE it also posts the beat to DILSHAN's
phone server (ARVEX_RC_BEAT_URL, ARVEX_RC_BEAT_TOKEN, 3 s) and keeps the voice switch DILSHAN sends back.

    python scripts/rc_keepwarm.py             # check, start the session if it's gone, write the beat
    python scripts/rc_keepwarm.py --dry-run   # say what it would do; start, write and post nothing

ARVEX_RC_KEEPWARM=off in .env starts nothing (the beat still says "off"). A start that the next run finds gone again
counts as failed too. After two failures in a row it tries once every 10 minutes. Each start's time to running is
appended to data/rc_timing.log. The output and the log hold the laptop name, statuses and seconds only: never the
token or the address.

Idle refresh (#1835): the Claude app parks a session nobody used for a while, and its task still shows Running. So a
running session whose newest prompt, finished reply or restart in data/rc_timing.log (the timing hooks' lines) is
older than ARVEX_RC_IDLE_MIN minutes (default 40), with no reply being written, is ended (`schtasks /End`, the same
one task) and started again. No prompt is ever sent to it. A refresh that doesn't bring it back is `parked`.
"""

from __future__ import annotations

import argparse
import os
import sys
import urllib.request  # noqa: F401  (the tests patch rc_keepwarm.urllib.request)
from collections.abc import Callable
from datetime import datetime, timedelta
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from arvex.config import PROJECT_ROOT, load_env_file  # noqa: E402
from arvex.watch.office_state import _iso  # noqa: E402
from arvex.watch.rc_warm import (  # noqa: E402
    BEAT_FILE,
    ENV_SWITCH,
    HUB,
    IDLE_AFTER,
    IDLE_ENV,
    LAPTOPS,
    SESSION_TASK,
    SETTING_FILE,
    TIMING_LOG,
    TOKEN_ENV,
    URL_ENV,
    Turns,
    beat_dict,
    decide,
    idle_after,
    idle_since,
    keepwarm_on,
    next_beat,
    read_beat,
    read_turns,
    save_beat,
    save_setting,
    turn_open,
)

# Posting the beat, re-exported so the old names keep working.
from scripts.rc_beat_post import MAX_REPLY, POST_TIMEOUT, Setup, beat_body, beat_url, post_beat, switch_from  # noqa: E402, F401, E501
from scripts.rc_hook_settings import installed as hooks_installed  # noqa: E402

# The session task (schtasks and the waits), re-exported so the old names keep working.
from scripts.rc_session_task import (  # noqa: E402, F401
    COME_UP_WITHIN,
    END_WITHIN,
    POLL_EVERY,
    QUERY_TIMEOUT,
    RUNNING,
    Clock,
    Schtasks,
    end_session,
    is_running,
    run_schtasks,
    start_session,
    wait_ended,
    wait_running,
)
from scripts.rc_timing_log import MAX_LOG_BYTES, TAIL_BYTES, log_timing, read_tail  # noqa: E402, F401

DATA = PROJECT_ROOT / "data"
SETTINGS_LOCAL = PROJECT_ROOT / ".claude" / "settings.local.json"  # where the timing hooks live (#1835)
Poster = Callable[[str, bytes, str], "bytes | None"]  # url, body, token -> the reply, or None when it didn't go


def _minutes(seconds: float) -> int:
    return max(0, int(seconds // 60))


def idle_note(turns: Turns, idle: datetime | None, now: datetime, idle_for: timedelta) -> str:
    """For --dry-run: how long the session has been idle and when it will be refreshed."""
    if turn_open(turns, now):
        return "turn open, no refresh"
    if idle is None:
        return "no timing hook line logged yet, no refresh"
    left = (idle + idle_for - now).total_seconds()
    due = "refresh due now" if left <= 0 else f"refresh due in {_minutes(left + 59)} min"
    return f"idle {_minutes((now - idle).total_seconds())} min, {due}"


def laptop_name(value: str | None) -> str:
    name = (value or "").strip().upper()
    if name not in LAPTOPS:
        raise Setup(f"this PC isn't one of {', '.join(LAPTOPS)}")
    return name


def run_once(*, laptop: str, data: Path, env_switch: str | None, url: str, token: str, dry_run: bool,
             schtasks: Schtasks = run_schtasks, post: Poster = post_beat, clock: Clock | None = None,
             idle_for: timedelta = IDLE_AFTER, hooked: bool = False) -> str:
    """One run. Returns the line to print: the laptop, the action and the outcome only. `hooked`: both timing hooks
    are installed; without them nothing shows a reply being written, so an idle session is never refreshed."""
    clock = clock or Clock()
    now = clock.now()
    beat_path, setting_path = data / BEAT_FILE, data / SETTING_FILE
    last = read_beat(beat_path)
    if last is not None and last.laptop != laptop:
        last = None  # a copied data folder: start this laptop's count afresh
    enabled = keepwarm_on(env_switch, setting_path)
    running = enabled and is_running(schtasks)
    turns = read_turns(read_tail(data / TIMING_LOG), laptop, now) if enabled else Turns()
    idle = idle_since(turns, now, last) if hooked else None
    action = decide(running, last, now, enabled, idle, idle_for)
    came_up = False
    took: float | None = None
    idle_min = _minutes((now - idle).total_seconds()) if idle is not None else 0
    if action == "start" and dry_run:
        return f"{laptop}: session not running; dry run, would start '{SESSION_TASK}'"
    if action == "refresh" and dry_run:
        return f"{laptop}: idle {idle_min} min; dry run, would end and start '{SESSION_TASK}'"
    if action in ("start", "refresh"):
        started_at = clock.mono()
        ended = action == "start" or (end_session(schtasks) and wait_ended(schtasks, clock))
        if ended and start_session(schtasks):
            came = wait_running(schtasks, clock)
            came_up = came is not None
            took = clock.mono() - started_at if came_up else None
        result = f"took_s={took:.1f}" if took is not None else "result=failed"
        why = " why=idle" if action == "refresh" else ""
        log_timing(data / TIMING_LOG, f"rc_restart laptop={laptop} at={_iso(now)} {result}{why}")
    beat = next_beat(laptop, last, now, action, came_up, turns.done)
    outcome = {"alive": "running", "off": "keep-warm off, started nothing",
               "wait": f"still down after {beat.fails} tries; next try within 10 minutes",
               "start": f"restarted in {took:.1f} s" if took is not None else "start failed",
               "refresh": (f"idle {idle_min} min, refreshed in {took:.1f} s" if took is not None
                           else f"idle {idle_min} min, refresh failed"),
               "hold": f"idle, not refreshed after {beat.fails} tries; next try within 10 minutes"}[action]
    if dry_run:
        note = ""
        if action == "alive":
            note = f", {idle_note(turns, idle, now, idle_for) if hooked else 'timing hooks not installed, no refresh'}"
        return f"{laptop}: {outcome}{note}; dry run, wrote and posted nothing"
    try:
        save_beat(beat_path, beat)
    except OSError:
        outcome += "; couldn't save the heartbeat"
    if laptop == HUB:
        return f"{laptop}: {outcome}"
    if not (url and token):
        return f"{laptop}: {outcome}; post: not set up"
    switch = switch_from(post(url, beat_body(beat_dict(beat), now), token))  # with the runner pause (#1665)
    if switch is None:
        return f"{laptop}: {outcome}; post: DILSHAN didn't take it"
    try:
        save_setting(setting_path, switch)
    except OSError:
        return f"{laptop}: {outcome}; post: sent, couldn't save the switch"
    return f"{laptop}: {outcome}; post: sent, keep-warm {'on' if switch else 'off'}"


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Keep this laptop's Claude Remote Control session running.")
    parser.add_argument("--dry-run", action="store_true", help="say what it would do; start, write and post nothing")
    parser.add_argument("--data-dir", default=str(DATA), help=argparse.SUPPRESS)
    args = parser.parse_args(argv)
    load_env_file(PROJECT_ROOT / ".env")
    try:
        laptop = laptop_name(os.environ.get("COMPUTERNAME"))
        url = os.environ.get(URL_ENV, "").strip()
        print(run_once(laptop=laptop, data=Path(args.data_dir), env_switch=os.environ.get(ENV_SWITCH),
                       url=beat_url(url) if url and laptop != HUB else "",
                       token=os.environ.get(TOKEN_ENV, "").strip(), dry_run=args.dry_run,
                       idle_for=idle_after(os.environ.get(IDLE_ENV)), hooked=hooks_installed(SETTINGS_LOCAL)))
    except Setup as exc:
        print(f"RC keep-warm can't run: {exc}")
        return 2
    return 0


if __name__ == "__main__":
    sys.exit(main())
