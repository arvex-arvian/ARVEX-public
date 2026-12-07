"""Merge queue (#1476): merges approved PRs one at a time, each up to date with main. The office's only merger.

A plain script, no Claude, that a Windows scheduled task runs every 5 minutes (scripts/install-merge-queue.ps1). The
decisions are in arvex/watch/merge_queue.py; this file is the lock, the settings, Gitea and git, the heartbeat and
the log.

    python scripts/merge_queue.py             # one tick: move the queue as far as it can go now
    python scripts/merge_queue.py --dry-run   # print what it would do; push, label, comment, merge and save nothing

Each tick it rewrites data/merge_queue_beat.json first and adds one line to data/merge_queue.log (PR numbers, states,
short shas; never titles or tokens). Point ARVEX_MERGE_HEARTBEAT and ARVEX_MERGE_LOG at those two files and the
office self-check's `helper_down` and `helper_quiet` watch the queue. In flight is data/merge_queue.json; deleting it
is safe. data/merge_queue.lock keeps a second copy out (stale after 30 minutes).

Gitea calls use ARVEX_MERGE_QUEUE_TOKEN (an office bot account with write rights, never the voice token). git pushes
from its own clone, ARVEX_MERGE_QUEUE_CLONE (default C:\\gitea\\office-tools\\merge-queue\\repo), with the credentials
set up there; it only ever pushes a merge commit with a plain `git push`. ARVEX_MERGE_QUEUE=off is the kill switch.
Gitea or git down: the tick ends with the state unchanged and the next one tries again. See docs/office-runbook.md.

The Gitea calls are in scripts/merge_queue_forge.py, the git work in scripts/merge_queue_git.py and the lock and saved
state in scripts/merge_queue_files.py (moved there in #1773); this file re-exports them.
"""

from __future__ import annotations

import argparse
import asyncio
import json
import os
import sys
from collections.abc import Callable
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
import aiohttp  # noqa: E402

from arvex.config import PROJECT_ROOT, load_env_file  # noqa: E402
from arvex.watch.gitea import DEFAULT_REPO, DEFAULT_URL, GiteaClient  # noqa: E402
from arvex.watch.merge_queue import ForgeDown, QueueState, state_to_json, step  # noqa: E402
from arvex.watch.office_state import _iso  # noqa: E402
from scripts.merge_queue_files import LOCK_STALE, _stale, _write, acquire, load_queue, release  # noqa: E402, F401
from scripts.merge_queue_forge import (  # noqa: E402, F401  (re-exported: moved, #1773)
    _CLOSES,
    FIXER,
    GATE,
    MAX_PAGES,
    MERGEABLE_REFUSALS,
    PAGE,
    GiteaForge,
)
from scripts.merge_queue_git import GIT_TIMEOUT, LocalGit, Runner  # noqa: E402, F401
from scripts.office_queue_topup import write_log  # noqa: E402

DATA = PROJECT_ROOT / "data"
STATE_FILE = "merge_queue.json"
LOCK_FILE = "merge_queue.lock"
BEAT_FILE = "merge_queue_beat.json"
LOG_FILE = "merge_queue.log"
CLONE = Path(r"C:\gitea\office-tools\merge-queue\repo")  # or ARVEX_MERGE_QUEUE_CLONE
MAX_STEPS = 12  # moves in one tick; each PR merged takes about four
# seconds. A git command already running when this fires still finishes (it is in a thread), so this plus one
# GIT_TIMEOUT stays inside the scheduled task's 4-minute limit; else Windows kills the run with the lock still held.
RUN_TIMEOUT = 150.0
CALL_TIMEOUT = 15.0  # seconds per Gitea call


class Setup(Exception):
    """Something the queue needs isn't set; the message is safe to print."""


async def tick(*, data: Path, forge: Any, git: Any, now: Callable[[], datetime], dry_run: bool = False,
               switch: str = "") -> str:
    """One run of the scheduled task. Returns the line it logged (or, in a dry run, would have)."""
    if dry_run:
        return await _moves(load_queue(data / STATE_FILE), data, forge, git, now, True)
    started = now()
    _write(data / BEAT_FILE, json.dumps({"at": _iso(started)}))
    if switch.strip().lower() == "off":
        line = "ARVEX_MERGE_QUEUE=off: nothing done"
    elif not acquire(data / LOCK_FILE, started):
        line = "another run holds the lock: nothing done"
    else:
        try:
            line = await _moves(load_queue(data / STATE_FILE), data, forge, git, now, False)
        finally:
            release(data / LOCK_FILE)
    line = f"{_iso(started)} {line}"
    try:
        write_log(data / LOG_FILE, line)
    except OSError:
        print("Couldn't write the merge queue's log")
    return line


async def _moves(state: QueueState, data: Path, forge: Any, git: Any, now: Callable[[], datetime],
                 dry_run: bool) -> str:
    lines: list[str] = []
    for _ in range(MAX_STEPS):
        try:
            out = await step(state, forge, git, now(), dry_run)
        except ForgeDown as exc:
            lines.append(f"Gitea or git can't be used ({exc}): state kept, next tick tries again")
            break
        lines.append(out.line)
        if out.state != state and not dry_run:
            _write(data / STATE_FILE, json.dumps(state_to_json(out.state)))
        state = out.state
        if not out.again:
            break
    return "; ".join(lines)


def _settings() -> tuple[str, Path, str, str]:
    """The token, clone, Gitea URL and repo from the environment (.env already loaded)."""
    token = os.environ.get("ARVEX_MERGE_QUEUE_TOKEN", "").strip()
    if not token:
        raise Setup("ARVEX_MERGE_QUEUE_TOKEN isn't set in .env")
    clone = Path(os.environ.get("ARVEX_MERGE_QUEUE_CLONE", "").strip() or CLONE)
    if not (clone / ".git").exists():
        raise Setup("the queue's clone isn't there (ARVEX_MERGE_QUEUE_CLONE); see docs/office-runbook.md")
    url = os.environ.get("ARVEX_GITEA_URL", "").strip() or DEFAULT_URL
    # office_bots counts Gitea's bots (gitea-actions, arvex-bot) as the approver only when it sees a Gitea URL.
    # Left blank, the default is still Gitea, so say so; else no approval would ever carry after a catch-up.
    os.environ["ARVEX_GITEA_URL"] = url
    repo = os.environ.get("ARVEX_GITEA_REPO", "").strip() or DEFAULT_REPO
    return token, clone, url, repo


async def _main(args: argparse.Namespace) -> str:
    load_env_file(PROJECT_ROOT / ".env")
    token, clone, url, repo = _settings()
    try:
        gitea = GiteaClient(url, token, repo, timeout=CALL_TIMEOUT)
    except ValueError as exc:
        raise Setup(str(exc)) from None
    try:
        return await tick(data=Path(args.data_dir), forge=GiteaForge(gitea), git=LocalGit(clone), now=_now,
                          dry_run=args.dry_run, switch=os.environ.get("ARVEX_MERGE_QUEUE", ""))
    finally:
        await gitea.close()


def _now() -> datetime:
    return datetime.now(timezone.utc)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Merge approved PRs one at a time, each up to date with main.")
    parser.add_argument("--dry-run", action="store_true",
                        help="print what it would do; push, label, comment, merge and save nothing")
    parser.add_argument("--data-dir", default=str(DATA), help=argparse.SUPPRESS)
    args = parser.parse_args(argv)
    try:
        print(asyncio.run(asyncio.wait_for(_main(args), RUN_TIMEOUT)))
    except Setup as exc:
        print(f"Merge queue can't run: {exc}")
        return 2
    except (TimeoutError, asyncio.TimeoutError, aiohttp.ClientError, OSError) as exc:
        print(f"Merge queue run failed ({type(exc).__name__})")
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
