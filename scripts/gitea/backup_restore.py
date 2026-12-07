"""The checks restore.ps1 uses (#1030): pick a day, check hashes, unpack safely, rebuild Gitea's database, the drill.

Split out of backup_private.py (#1776), which re-exports every name here. Standard library only.
"""

from __future__ import annotations

import json
import shutil
import sqlite3
import tarfile
from collections.abc import Iterable
from pathlib import Path, PurePosixPath

from backup_common import BackupError, archive_names, sha256


def pick_day(listing: Iterable[str], day: str | None = None) -> str | None:
    """The newest day folder that holds all three archives, from `rclone lsf -R --files-only`."""
    found: dict[str, set[str]] = {}
    for line in listing:
        parts = line.strip().replace("\\", "/").split("/")
        if len(parts) == 2:
            found.setdefault(parts[0], set()).add(parts[1])
    for folder in sorted(found, reverse=True):
        if day and folder != day:
            continue
        if set(archive_names(folder)) <= found[folder]:
            return folder
    return None


def check_hashes(manifest: dict, folder: Path) -> list[str]:
    problems = []
    for name, want in manifest.get("hashes", {}).items():
        path = folder / name
        if not path.is_file():
            problems.append(f"{name} is missing")
        elif sha256(path) != want:
            problems.append(f"{name} does not match the backup's record (damaged download?)")
    return problems


def safe_extract(archive: Path, dest: Path) -> int:
    """Unpack only plain files and folders that stay inside `dest`. Returns how many files."""
    dest = dest.resolve()
    count = 0
    with tarfile.open(archive, "r") as tar:
        members = tar.getmembers()
        for m in members:
            target = (dest / m.name).resolve()
            if PurePosixPath(m.name).is_absolute() or ".." in PurePosixPath(m.name).parts \
                    or not (m.isfile() or m.isdir()) or (target != dest and dest not in target.parents):
                raise BackupError(f"refusing to unpack {archive.name}: unsafe entry {m.name!r}")
        for m in members:
            if m.isdir():
                (dest / m.name).mkdir(parents=True, exist_ok=True)
                continue
            target = dest / m.name
            target.parent.mkdir(parents=True, exist_ok=True)
            src = tar.extractfile(m)
            with target.open("wb") as f:
                shutil.copyfileobj(src, f)
            count += 1
    return count


def restore_db(sql: Path, db: Path) -> None:
    """Build Gitea's SQLite database from the dump's gitea-db.sql. Never writes over a database."""
    if db.exists():
        raise BackupError(f"{db} already exists; move it away first")
    db.parent.mkdir(parents=True, exist_ok=True)
    try:
        con = sqlite3.connect(db)
        try:
            # A new file, deleted on any failure: no journal and no flush per INSERT keeps the rebuild to minutes.
            con.execute("PRAGMA journal_mode=OFF")
            con.execute("PRAGMA synchronous=OFF")
            con.executescript(sql.read_text(encoding="utf-8"))
        finally:
            con.close()
    except (sqlite3.Error, UnicodeDecodeError) as exc:
        db.unlink(missing_ok=True)
        raise BackupError(f"could not rebuild the Gitea database ({type(exc).__name__})") from None


def drill_verdict(manifest: dict, restored: dict[str, int], present: int,
                  check_exit: int) -> tuple[bool, list[str]]:
    """Compare what the drill restored with the backup's own record. Returns (passed, report lines)."""
    lines = []
    reasons = []
    for key, label in (("repos", "repos"), ("issues", "issues"), ("repo_dirs", "repo folders")):
        want, got = manifest.get(key), restored.get(key)
        lines.append(f"{label}: {got} restored, {want} in the backup")
        if want is None or got != want:
            reasons.append(f"{label} {got} of {want}")
    want = manifest.get("data_files", 0)
    lines.append(f"data files: {present} restored, {want} in the backup")
    if present != want:
        reasons.append(f"data files {present} of {want}")
    if check_exit != 0:
        reasons.append(f"arvex --check failed (exit {check_exit})")
    lines.append("DRILL PASS" if not reasons else f"DRILL FAIL: {'; '.join(reasons)}")
    return not reasons, lines


def data_present(manifest: dict, data_dir: Path) -> int:
    return sum(1 for rel in manifest.get("data_list", []) if (data_dir / rel).is_file())


def _read_manifest(path: Path) -> dict:
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        raise BackupError(f"no readable manifest at {path}") from None
