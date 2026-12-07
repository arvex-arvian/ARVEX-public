"""Shared parts of the nightly backup (#1030): the archive names, the error, age, hashes and Gitea's counts.

Split out of backup_private.py (#1776), which re-exports every name here. Standard library only.
"""

from __future__ import annotations

import hashlib
import json
import sqlite3
import subprocess
from collections.abc import Callable
from pathlib import Path

AGE_TIMEOUT = 30 * 60  # a ~2 GB archive takes a few minutes; this only stops a hung age
BIG_ARCHIVE = 2 * 1024**3
ARCHIVES = ("gitea-dump-{day}.zip.age", "bundles-{day}.tar.age", "arvex-private-{day}.tar.age")
JOB_RUNNING = 6  # Gitea's action_run_job.status for a job a runner has picked up (as in scripts/hq_jobs.py)
BUSY_TIMEOUT = 3  # seconds; Gitea is writing to its database while the backup waits, as when HQ reads it
NO_KEY = "no backup password set up: run scripts\\gitea\\backup-setup.ps1 once"

Encrypt = Callable[[Path, Path], None]


class BackupError(Exception):
    """A step failed; the message is safe to log (paths and exit codes only)."""


def archive_names(day: str) -> list[str]:
    return [name.format(day=day) for name in ARCHIVES]


def age_encryptor(age: str, recipient: Path, timeout: float = AGE_TIMEOUT) -> Encrypt:
    """Encrypt src to dst for the public key in `recipient`. A failure leaves no dst behind."""

    def encrypt(src: Path, dst: Path) -> None:
        try:
            done = subprocess.run([age, "-R", str(recipient), "-o", str(dst), str(src)],
                                  capture_output=True, timeout=timeout)
        except (OSError, subprocess.TimeoutExpired) as exc:
            dst.unlink(missing_ok=True)
            raise BackupError(f"age could not encrypt {src.name} ({type(exc).__name__})") from None
        if done.returncode != 0 or not dst.is_file():
            dst.unlink(missing_ok=True)
            raise BackupError(f"age could not encrypt {src.name} (exit {done.returncode})")

    return encrypt


def sha256(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as f:
        for block in iter(lambda: f.read(1 << 20), b""):
            h.update(block)
    return h.hexdigest()


def gitea_counts(gitea_db: Path, repos_dir: Path) -> dict[str, int]:
    """Repos and issues (pull requests included) in Gitea's database, and repo folders on disk."""
    if not gitea_db.is_file():
        raise BackupError(f"no Gitea database at {gitea_db}")
    try:
        con = sqlite3.connect(f"file:{gitea_db.as_posix()}?mode=ro", uri=True, timeout=30)
        try:
            repos = con.execute("SELECT COUNT(*) FROM repository").fetchone()[0]
            issues = con.execute("SELECT COUNT(*) FROM issue").fetchone()[0]
        finally:
            con.close()
    except sqlite3.Error as exc:
        raise BackupError(f"could not count repos and issues in {gitea_db.name} ({type(exc).__name__})") from None
    repo_dirs = sum(1 for _ in repos_dir.glob("*/*.git")) if repos_dir.is_dir() else 0
    return {"repos": repos, "issues": issues, "repo_dirs": repo_dirs}


def running_jobs(gitea_db: Path) -> list[int]:
    """The ids of the jobs running now, on every runner and in every repo (#1455). Raises BackupError if unreadable:
    the backup then waits out its cap instead of taking the office for idle."""
    if not gitea_db.is_file():
        raise BackupError(f"no Gitea database at {gitea_db}")
    try:
        con = sqlite3.connect(f"file:{gitea_db.as_posix()}?mode=ro", uri=True, timeout=BUSY_TIMEOUT)
        try:
            rows = con.execute("SELECT id FROM action_run_job WHERE status = ? ORDER BY id", (JOB_RUNNING,)).fetchall()
        finally:
            con.close()
    except sqlite3.Error as exc:
        raise BackupError(f"could not read the running jobs in {gitea_db.name} ({type(exc).__name__})") from None
    return [row[0] for row in rows]


def wal_mb(gitea_db: Path) -> float:
    """The size in MB of the database's write log (`<db>-wal`), from `stat`. No file: 0 (nothing pending)."""
    try:
        return round(gitea_db.with_name(gitea_db.name + "-wal").stat().st_size / 1024**2, 1)
    except FileNotFoundError:
        return 0.0


def wal_checkpoint(gitea_db: Path) -> tuple[float, float]:
    """#2357: fold the write log into the database and cut it to 0 bytes (`PRAGMA wal_checkpoint(TRUNCATE)`). Only
    while Gitea is stopped: backup.ps1 runs it after a confirmed stop. Returns the WAL's MB before and after."""
    if not gitea_db.is_file():
        raise BackupError(f"no Gitea database at {gitea_db}")
    before = wal_mb(gitea_db)
    try:
        con = sqlite3.connect(f"file:{gitea_db.as_posix()}?mode=rw", uri=True, timeout=30)  # rw: never creates one
        try:
            busy = con.execute("PRAGMA wal_checkpoint(TRUNCATE)").fetchone()[0]
        finally:
            con.close()
    except (sqlite3.Error, OSError) as exc:
        raise BackupError(f"could not checkpoint {gitea_db.name} ({type(exc).__name__})") from None
    if busy:
        raise BackupError(f"could not checkpoint {gitea_db.name}: still in use")
    return before, wal_mb(gitea_db)


def load_config(path: Path) -> dict:
    try:
        config = json.loads(path.read_text(encoding="utf-8-sig"))
    except (OSError, ValueError):
        raise BackupError(f"{NO_KEY} (no readable {path.name})") from None
    for key in ("age", "recipient", "arvex_root"):
        if not config.get(key):
            raise BackupError(f"{path.name} has no '{key}': run scripts\\gitea\\backup-setup.ps1 again")
    return config
