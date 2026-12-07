"""Mouse Without Borders watchdog (#1942), run every minute on DILSHAN and PRIVATE by scripts/install-mwb-watchdog.ps1.

A plain script, no Claude, no admin rights. Each run:
  1. MWB isn't running: start it (reason `not-running`).
  2. MWB runs but the other PC doesn't answer on MWB's port, on its LAN address or its tailnet address: stop and start
     it once (reason `peer-unreachable`). Another such restart waits RESTART_GAP, doubling each time up to MAX_GAP and
     starting over when the peer answers, so a PC that is switched off isn't restarted into for ever.
  3. Each restart is one line in data/mwb_restarts.jsonl (time, PC, reason, which path answered), for HQ WATCH.
  4. More than MAX_PER_HOUR restarts in the last hour sends one ntfy push (then none for an hour).

The peer addresses live only in data/mwb.local.json on each PC (git-ignored):
    {"exe": "C:\\...\\MouseWithoutBorders.exe", "peer_lan": "192.168.x.y", "peer_tailnet": "100.x.y.z"}
The LAN address is tried first, so both PCs at home use the direct path. The addresses are never printed, logged or
pushed: output and log hold the PC name, reasons and "lan"/"tailnet" only.

    python scripts/mwb_watchdog.py             # check, fix, log
    python scripts/mwb_watchdog.py --dry-run   # say what it would do; start, stop, write and push nothing
"""

from __future__ import annotations

import argparse
import json
import os
import shutil
import subprocess
import sys
from collections.abc import Callable
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from arvex.config import PROJECT_ROOT, load_env_file  # noqa: E402
from arvex.watch.office_state import save_atomic  # noqa: E402
from scripts.mwb_ops import Ops, ntfy_push, windows_ops  # noqa: E402

LAPTOPS = ("DILSHAN", "PRIVATE")
RESTART_GAP = timedelta(minutes=10)  # first wait after a peer-unreachable restart; doubles while the peer stays away
MAX_GAP = timedelta(hours=6)
MAX_PER_HOUR = 3
LOG_NAME = "mwb_restarts.jsonl"
STATE_NAME = "mwb_state.json"
CONFIG_NAME = "mwb.local.json"


class Setup(Exception):
    """The PC or its local config isn't ready; the message says what to do (and never holds an address)."""


@dataclass
class Config:
    exe: str
    peers: tuple[tuple[str, str], ...]  # (path name, address), tried in this order


def load_config(path: Path) -> Config:
    try:
        raw = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        raise Setup(f"data/{path.name} is missing or isn't valid JSON") from None
    exe = raw.get("exe") if isinstance(raw, dict) else None
    if not isinstance(exe, str) or not exe.strip():
        raise Setup(f'data/{path.name} needs an "exe" path')
    peers = tuple((name, raw[key].strip()) for name, key in (("lan", "peer_lan"), ("tailnet", "peer_tailnet"))
                  if isinstance(raw.get(key), str) and raw[key].strip())
    return Config(exe.strip(), peers)


def peer_path(peers: tuple[tuple[str, str], ...], reachable: Callable[[str], bool]) -> str | None:
    """The first path (lan, then tailnet) whose address answers; None when none does."""
    return next((name for name, addr in peers if reachable(addr)), None)


def _read_json(path: Path) -> dict:
    """The state, or the `.bak` copy when the file is broken, or {} (the limits then start over)."""
    for p in (path, path.with_name(path.name + ".bak")):
        try:
            raw = json.loads(p.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            continue
        if isinstance(raw, dict):
            return raw
    return {}


def _save(data: Path, state: dict) -> None:
    """Write the state through a temp file and keep the last good one as `.bak`. Raises OSError."""
    path = data / STATE_NAME
    if path.exists():
        shutil.copyfile(path, path.with_name(path.name + ".bak"))
    save_atomic(path, json.dumps(state))


def _times(values: object, now: datetime) -> list[datetime]:
    out: list[datetime] = []
    for v in values if isinstance(values, list) else []:
        try:
            t = datetime.fromisoformat(v)
        except (TypeError, ValueError):
            continue
        if t.tzinfo is not None:
            out.append(min(t, now))  # a clock stepped back must not hide a recent restart
    return out


def run_once(*, pc: str, data: Path, config: Config, ops: Ops, now: datetime, dry_run: bool,
             push: Callable[[str], bool] | None = None) -> str:
    """One check. Returns the line to print. Never raises for a failed start, a full disk or a failed push."""
    state = _read_json(data / STATE_NAME)
    restarts = _times(state.get("restarts"), now)  # when this PC restarted it, newest last
    streak = state.get("peer_streak") if isinstance(state.get("peer_streak"), int) else 0
    streak = max(0, min(streak, 20))
    reason = ""
    try:
        running = ops.running()
    except (OSError, subprocess.SubprocessError):
        return f"{pc}: can't tell if it runs, left alone"  # unknown is not "stopped": a restart could do harm
    if not running:
        reason = "not-running"
    elif config.peers and peer_path(config.peers, ops.reachable) is None:
        last = max(restarts, default=None)
        if last is None or now - last >= min(RESTART_GAP * 2 ** max(streak - 1, 0), MAX_GAP):
            reason = "peer-unreachable"
    elif streak:
        streak = 0  # the peer answers again; the next outage starts at the short wait
        if not dry_run:
            try:
                _save(data, {**state, "peer_streak": 0})
            except OSError:
                pass  # the wait just stays long until the next run
    if not reason:
        return f"{pc}: mouse link ok"
    if dry_run:
        return f"{pc}: dry run, would restart it ({reason})"
    if reason == "peer-unreachable":
        try:
            ops.stop()
        except (OSError, subprocess.SubprocessError):
            return f"{pc}: couldn't stop it, left alone"
        streak += 1
    started = ops.start()
    restarts = [t for t in restarts if now - t < timedelta(hours=1)] + [now]
    line = {"time": now.isoformat(timespec="seconds"), "pc": pc, "reason": reason, "started": started}
    pushed_at = _times([state.get("pushed_at")], now)
    too_many = len(restarts) > MAX_PER_HOUR and not (pushed_at and now - pushed_at[0] < timedelta(hours=1))
    told = False
    if too_many and push is not None:
        told = push(f"ARVEX: the mouse link on {pc} restarted {len(restarts)} times in the last hour")
    new_state = {"restarts": [t.isoformat(timespec="seconds") for t in restarts],
                 "pushed_at": now.isoformat(timespec="seconds") if told else state.get("pushed_at", ""),
                 "peer_streak": streak}
    try:
        data.mkdir(parents=True, exist_ok=True)
        with (data / LOG_NAME).open("a", encoding="utf-8") as fh:
            fh.write(json.dumps(line) + "\n")
        _save(data, new_state)
    except OSError:
        print("Couldn't save the watchdog's log")  # the restart still happened; a missed line is not worth a crash
    note = " (push sent)" if told else (" (push skipped)" if too_many else "")
    return f"{pc}: restarted it ({reason}), {'started' if started else 'did not start'}{note}"


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Keep Mouse Without Borders running and linked.")
    parser.add_argument("--dry-run", action="store_true", help="say what it would do; change and write nothing")
    parser.add_argument("--data-dir", default=str(PROJECT_ROOT / "data"), help=argparse.SUPPRESS)
    args = parser.parse_args(argv)
    load_env_file(PROJECT_ROOT / ".env")
    data = Path(args.data_dir)
    try:
        pc = (os.environ.get("COMPUTERNAME") or "").strip().upper()
        if pc not in LAPTOPS:
            raise Setup(f"this PC isn't one of {', '.join(LAPTOPS)}")
        config = load_config(data / CONFIG_NAME)
    except Setup as exc:
        print(f"MWB watchdog can't run: {exc}")
        return 2
    print(run_once(pc=pc, data=data, config=config, ops=windows_ops(config.exe),
                   now=datetime.now(timezone.utc), dry_run=args.dry_run, push=ntfy_push))
    return 0


if __name__ == "__main__":
    sys.exit(main())
