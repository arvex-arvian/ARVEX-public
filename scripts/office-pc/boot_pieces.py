"""The office pieces that must come back by themselves after a reboot (#1519), as data.

`docs/office/boot-inventory.md` is the same list for people; `tests/test_office_pc_boot_rules.py` keeps the two in
step. Every name here is fixed in code: `boot_check.py` puts them into its read-only PowerShell reads, so nothing
from a file, the environment or Gitea ever reaches a command.
"""
from __future__ import annotations

from dataclasses import dataclass
from datetime import timedelta

OFFICE, PRIVATE = "office", "private"  # DILSHAN (runs Gitea) and PRIVATE
LAPTOPS = (OFFICE, PRIVATE)

# What one probe reads. `boot_check.py` has one reader per kind; `boot_rules.judge` one rule per kind.
SERVICE = "service"  # a Windows service is Running
TASK_RUNNING = "task_running"  # a scheduled task is Running now
TASK_RAN = "task_ran_since_boot"  # a scheduled task started after the boot and its last run didn't fail
PROCESS = "process"  # a process from PROCESSES is running
HTTP = "http"  # a local URL answers 200
FILE_FRESH = "file_fresh"  # a file was written after the boot, and recently (STALE_AFTER)
DOCKER = "docker"  # `docker info` answers within boot_check.DOCKER_TIMEOUT
KINDS = (SERVICE, TASK_RUNNING, TASK_RAN, PROCESS, HTTP, FILE_FRESH, DOCKER)

FEED_FILE = r"C:\gitea\www\office\bugs\events.json"  # as arvex/watch/local_checks (ARVEX_BUG_FEED's default)
HQ_FILE = r"C:\gitea\www\office\data.json"  # as arvex/watch/local_checks (ARVEX_HQ_DATA's default)
# Same ages as FEED_STALE_AFTER and HQ_STALE_AFTER in arvex/watch/local_checks_base.py (this folder is copied to
# C:\gitea\office-tools as loose files, so it can't import arvex/); a test keeps them equal.
STALE_AFTER = {FEED_FILE: timedelta(minutes=5), HQ_FILE: timedelta(minutes=20)}

# The processes a PROCESS probe may look for: runner markers as runner_windows.RUNNERS (the text in an act_runner
# command line), and the Claude desktop app as claude_app_guard.py counts it.
PROCESSES = {
    "runner2": "runner",
    "runner3": "runner",
    "gitea-runner": "runner",  # PRIVATE's runner, from scripts/gitea/join-runner.ps1 (C:\gitea-runner)
    "claude-app": "claude",
}
GITEA_HEALTH = "http://127.0.0.1:3000/api/healthz"  # no token needed

Probe = tuple[str, str]  # (kind, target)


@dataclass(frozen=True)
class Piece:
    """One office piece on one laptop. `needs` are more probes that must pass too. `admin`: its probes read SYSTEM
    tasks or processes, which only an elevated check can see. `optional`: a task that isn't there is "not installed"
    (PASS), not missing."""

    key: str
    laptop: str
    kind: str
    target: str
    needs: tuple[Probe, ...] = ()
    admin: bool = False
    optional: bool = False

    @property
    def probes(self) -> tuple[Probe, ...]:
        return ((self.kind, self.target), *self.needs)


def _runner(name: str, laptop: str, task: str, marker: str) -> Piece:
    return Piece(f"runner:{name}", laptop, TASK_RUNNING, task, ((PROCESS, marker),), admin=True)


def _claude(laptop: str) -> list[Piece]:
    return [Piece("claude-app", laptop, PROCESS, "claude-app"),
            Piece("rc-keepwarm", laptop, TASK_RAN, "ARVEX RC keep-warm", optional=True),
            Piece("rc-session", laptop, TASK_RUNNING, "ARVEX RC session", optional=True)]


PIECES: tuple[Piece, ...] = (
    _runner("DILSHAN-2", OFFICE, "ARVEX runner 2", "runner2"),
    _runner("DILSHAN-3", OFFICE, "ARVEX runner 3", "runner3"),
    Piece("gitea", OFFICE, SERVICE, "gitea", ((HTTP, GITEA_HEALTH),)),
    Piece("docker", OFFICE, DOCKER, "docker"),
    Piece("delivery-lead", OFFICE, TASK_RAN, "ARVEX delivery lead"),
    Piece("hq-refresh", OFFICE, TASK_RAN, "ARVEX HQ refresh", ((FILE_FRESH, HQ_FILE),)),
    Piece("watch-feed", OFFICE, TASK_RAN, "ARVEX bug watch feed", ((FILE_FRESH, FEED_FILE),)),
    Piece("office-alarm", OFFICE, TASK_RAN, "ARVEX office alarm"),  # it restarts a dead runner or feed
    Piece("merge-queue", OFFICE, TASK_RAN, "ARVEX merge queue"),
    *_claude(OFFICE),
    _runner("PRIVATE", PRIVATE, "ARVEX runner", "gitea-runner"),
    Piece("docker", PRIVATE, DOCKER, "docker"),
    Piece("office-alarm", PRIVATE, TASK_RAN, "ARVEX office alarm (outside)"),  # pushes when DILSHAN's Gitea is silent
    Piece("heartbeat-watch", PRIVATE, TASK_RAN, "ARVEX heartbeat watch"),  # no name in the repo: picked, see inventory
    *_claude(PRIVATE),
)


def pieces_for(laptop: str) -> list[Piece]:
    return [p for p in PIECES if p.laptop == laptop]
