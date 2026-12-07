"""Office alarm: pushes Dilshan's phone when the office stops or breaks, and once when it is back (#1152).

A plain script, no Claude, run once every 5 minutes by a Windows scheduled task (scripts/install-office-alarm.ps1)
and exits. It reads Gitea (GET); the one thing it ever writes there is the queue top-up's office-queue label. On disk
it writes its own small state files, like data/office_alarm.json (check ids and times, no Gitea text), and the
top-up's log. It works while ARVEX itself is down.

    python scripts/office_alarm.py                     # on DILSHAN: check the office, push what is wrong
    python scripts/office_alarm.py --outside HOST      # on PRIVATE: only check that DILSHAN's Gitea answers
    python scripts/office_alarm.py --dry-run           # print what would be sent; send and save nothing

Checks: scripts/office_alarm_checks.py; local check: scripts/office_alarm_local.py; push: scripts/office_alarm_push.py.

Once an hour it also tops up the office queue (#1300, scripts/office_queue_topup.py): with fewer than 10 tickets
ready it adds office-queue to the oldest safe ones, at most 3 a run and 6 an hour, each logged with its title in
data/office_topup.log, the one file here that holds Gitea text. It pushes once, and once when it clears, if under 3
are ready and nothing could be added, or if 3 runs in a row couldn't read Gitea (scripts/office_alarm_topup.py). Its
state is data/office_topup.json. --dry-run lists them and adds nothing.
"""

from __future__ import annotations

import argparse
import asyncio
import os
import subprocess
import sys
from datetime import datetime, timedelta
from pathlib import Path
from typing import Any

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
import aiohttp  # noqa: E402

from arvex.config import PROJECT_ROOT, load_env_file  # noqa: E402
from arvex.notify.channels import NtfyChannel  # noqa: E402
from arvex.watch.gitea import DEFAULT_REPO, DEFAULT_URL, GiteaClient  # noqa: E402
from arvex.watch.local_checks import RESTARTABLE  # noqa: E402
from arvex.watch.office_read import GITEA_DB, probe_healthz  # noqa: E402  (GITEA_DB: or ARVEX_GITEA_DB)
from arvex.watch.office_state import _iso, _time, load_state  # noqa: E402
from scripts.office_alarm_checks import _rc, rc_check, run_once, self_check  # noqa: E402, F401  (re-exported: moved, #1772)
from scripts.office_alarm_config import SELF_EVERY, Setup, _copy_root, _cost_cache, _now, _outside_url, _path  # noqa: E402, F401
from scripts.office_alarm_local import Starter, _load_runner_pause, _load_tries, local_check, runners_may_run  # noqa: E402, F401
from scripts.office_alarm_push import NTFY_TIMEOUT, _ntfy, _save, _tell, _unsent  # noqa: E402, F401
from scripts.office_alarm_topup import decide_topup, load_topup_state  # noqa: E402
from scripts.office_queue_status import QUEUE_STATUS_FILE, write_queue_status  # noqa: E402
from scripts.office_queue_topup import LOG_FILE, QUEUE_DRY, top_up, topup_text  # noqa: E402

DATA = PROJECT_ROOT / "data"
STATE_FILE = "office_alarm.json"
SELF_STATE_FILE = "office_selfcheck.json"
LOCAL_STATE_FILE = "office_localcheck.json"
RESTARTS_FILE = "office_restarts.json"  # when each key of RESTARTABLE was last started
TOPUP_STATE_FILE = "office_topup.json"
OUTSIDE_STATE_FILE = "office_alarm_outside.json"
ALERTS_FILE = "office_alerts.json"  # the skill's file in ARVEX: read here for the mode, never written
CALL_TIMEOUT = 2.5  # seconds per Gitea call
SELF_CALL_TIMEOUT = 15.0  # the self-check's compare of a release with main takes about 5 s
RUN_TIMEOUT = 90.0  # the whole run, inside the scheduled task's 2 minutes
LOCAL_TIMEOUT = 40.0  # the local check, restarts included, so the Gitea checks still get their turn
START_TIMEOUT = 10.0  # one schtasks /Run
# Where they live on DILSHAN. On any other PC these files don't exist, and their checks say nothing.
HELPER_LOG = Path(r"C:\gitea\log\auto-merge2.log")  # or ARVEX_MERGE_LOG
HELPER_BEAT = Path(r"C:\gitea\office-tools\live_plan.json")  # or ARVEX_MERGE_HEARTBEAT
BACKUP_WINDOW = Path(r"C:\gitea\backups\last-window.json")  # or ARVEX_BACKUP_WINDOW; backup.ps1 writes it (#1455)
BUG_FEED = Path(r"C:\gitea\www\office\bugs\events.json")  # or ARVEX_BUG_FEED; bug_watch_feed.DEFAULT_OUT
HQ_DATA = Path(r"C:\gitea\www\office\data.json")  # or ARVEX_HQ_DATA; what office_dashboard.py writes for HQ
OFFICE_SETTINGS = Path.home() / ".claude" / "settings.json"  # or ARVEX_OFFICE_SETTINGS: the office account's
DOCKER_GUARD_STATE = Path(r"C:\gitea\office-tools\docker_guard_state.json")  # docker_guard.py's pause (#1648)


async def start_task(name: str) -> bool:
    """Start one of the existing scheduled tasks in RESTARTABLE with `schtasks /Run`. True only when schtasks says it
    started it (exit 0). Any other name is refused. List arguments, no shell, and a timeout."""
    if name not in RESTARTABLE.values():
        return False
    try:
        proc = await asyncio.create_subprocess_exec(
            "schtasks", "/Run", "/TN", name, stdin=asyncio.subprocess.DEVNULL, stdout=asyncio.subprocess.DEVNULL,
            stderr=asyncio.subprocess.DEVNULL, creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
    except OSError:  # no schtasks: not Windows
        return False
    try:
        return await asyncio.wait_for(proc.wait(), START_TIMEOUT) == 0
    except (TimeoutError, asyncio.TimeoutError):
        try:
            proc.kill()  # schtasks itself hung; the task it may have started is left alone
        except ProcessLookupError:
            pass
        await proc.wait()
        return False


async def queue_topup(*, state_path: Path, log_path: Path, now: datetime, gitea: Any, channel: NtfyChannel | None,
                      alerts_path: Path | None = None, dry_run: bool = False) -> str | None:
    """The hourly queue top-up. None when its hour isn't up, else the line to print (numbers and sent/skipped only)."""
    state = load_topup_state(state_path)
    last = _time(state["last_run"])
    if not dry_run and last is not None and timedelta(0) <= now - last < SELF_EVERY:
        return None
    _save(state_path, {**state, "last_run": _iso(now)}, dry_run)  # first: a run that dies can't queue twice in an hour
    done = await top_up(gitea, now, log_path, dry_run)
    picked = done.added or done.planned
    tell, recovered, new = decide_topup(done, state, load_state(alerts_path)["mode"], now)  # queue dry or unreadable
    if not dry_run and done.ready is not None:  # the HQ page's "queue: N ready, refill: ok / dry since" (#1593)
        write_queue_status(state_path.with_name(QUEUE_STATUS_FILE), done.ready, new["problems"].get(QUEUE_DRY), now)
    numbers = ", ".join(f"#{n}" for n in picked) or "none"
    verb = "would add" if dry_run else "added"
    note = f"; {done.note}" if done.note else ""
    summary = f"queue top-up: ready {'unknown' if done.ready is None else done.ready}; {verb}: {numbers}{note}"
    return await _tell(state_path, state, new, tell, recovered, summary, topup_text, channel, dry_run)


async def _main(args: argparse.Namespace) -> str:
    load_env_file(PROJECT_ROOT / ".env")
    data = Path(args.data_dir)
    channel = _ntfy()
    gitea: GiteaClient | None = None
    self_gitea: GiteaClient | None = None
    try:
        if args.outside:
            url = _outside_url(args.outside)
            probe = lambda: probe_healthz(url)  # noqa: E731
            line = await run_once(state_path=data / OUTSIDE_STATE_FILE, now=_now(), probe=probe, channel=channel,
                                  outside=True, dry_run=args.dry_run)
            return f"{line}\n{await _rc(data, channel, None, args.dry_run)}"  # PRIVATE's own session
        token = os.environ.get("ARVEX_GITEA_TOKEN", "").strip()
        if not token:
            raise Setup("ARVEX_GITEA_TOKEN isn't set in .env")
        url = os.environ.get("ARVEX_GITEA_URL", "").strip() or DEFAULT_URL
        repo = os.environ.get("ARVEX_GITEA_REPO", "").strip() or DEFAULT_REPO
        try:
            gitea = GiteaClient(url, token, repo, timeout=CALL_TIMEOUT)
            self_gitea = GiteaClient(url, token, repo, timeout=SELF_CALL_TIMEOUT)
        except ValueError as exc:
            raise Setup(str(exc)) from None
        log_path = os.environ.get("ARVEX_MERGE_LOG", "").strip()
        lock = _path("ARVEX_BACKUP_WINDOW", BACKUP_WINDOW).with_name("backup.lock")  # the dump's, next to it (#1692)
        line = await run_once(state_path=data / STATE_FILE, now=_now(), probe=lambda: probe_healthz(url),
                              channel=channel, gitea=gitea, alerts_path=data / ALERTS_FILE,
                              merge_log=Path(log_path) if log_path else None, dry_run=args.dry_run,
                              runner_db=_path("ARVEX_GITEA_DB", GITEA_DB), backup_lock=lock)
        gitea_up = await probe_healthz(url)
        line = f"{line}\n{await _local(data, gitea_up, channel, args.dry_run)}"  # also while Gitea is down
        line = f"{line}\n{await _rc(data, channel, data / ALERTS_FILE, args.dry_run)}"
        if not gitea_up:
            return line  # Gitea down is told above; nothing trips or clears while it can't be read
        topped = await queue_topup(state_path=data / TOPUP_STATE_FILE, log_path=data / LOG_FILE, now=_now(),
                                   gitea=self_gitea, channel=channel, alerts_path=data / ALERTS_FILE,
                                   dry_run=args.dry_run)
        line = line if topped is None else f"{line}\n{topped}"
        checked = await self_check(state_path=data / SELF_STATE_FILE, now=_now(), gitea=self_gitea, channel=channel,
                                   alerts_path=data / ALERTS_FILE, dry_run=args.dry_run, copy=_copy_root(),
                                   helper_log=_path("ARVEX_MERGE_LOG", HELPER_LOG),
                                   helper_beat=_path("ARVEX_MERGE_HEARTBEAT", HELPER_BEAT),
                                   backup_window=_path("ARVEX_BACKUP_WINDOW", BACKUP_WINDOW),
                                   gitea_db=_path("ARVEX_GITEA_DB", GITEA_DB), cost_cache=_cost_cache())
        return line if checked is None else f"{line}\n{checked}"
    finally:
        for client in (gitea, self_gitea):
            if client is not None:
                await client.close()
        if channel is not None:
            await channel.close()


async def _local(data: Path, gitea_up: bool, channel: NtfyChannel | None, dry_run: bool) -> str:
    """The local check with its own time limit. ARVEX_OFFICE_RESTART=off keeps the pushes and starts nothing."""
    off = os.environ.get("ARVEX_OFFICE_RESTART", "").strip().lower() == "off"
    try:
        return await asyncio.wait_for(local_check(
            state_path=data / LOCAL_STATE_FILE, tries_path=data / RESTARTS_FILE, now=_now(), gitea_up=gitea_up,
            channel=channel, alerts_path=data / ALERTS_FILE, dry_run=dry_run,
            settings=_path("ARVEX_OFFICE_SETTINGS", OFFICE_SETTINGS), feed=_path("ARVEX_BUG_FEED", BUG_FEED),
            runner_db=_path("ARVEX_GITEA_DB", GITEA_DB), hq=_path("ARVEX_HQ_DATA", HQ_DATA),
            start=None if off else start_task, guard_state=DOCKER_GUARD_STATE), LOCAL_TIMEOUT)
    except (TimeoutError, asyncio.TimeoutError):
        return "local check: timed out"


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Push Dilshan's phone when the office stops or breaks.")
    parser.add_argument("--outside", metavar="HOST", help="the copy on another PC: only check that DILSHAN answers")
    parser.add_argument("--dry-run", action="store_true", help="print what would be sent; send and save nothing")
    parser.add_argument("--data-dir", default=str(DATA), help=argparse.SUPPRESS)
    args = parser.parse_args(argv)
    try:
        print(asyncio.run(asyncio.wait_for(_main(args), RUN_TIMEOUT)))
    except Setup as exc:
        print(f"Office alarm can't run: {exc}")
        return 2
    except (TimeoutError, asyncio.TimeoutError, aiohttp.ClientError, OSError) as exc:
        print(f"Office alarm run failed ({type(exc).__name__})")
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
