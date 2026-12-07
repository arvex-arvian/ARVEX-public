"""Daily backup of the ARVEX repo: every branch, tag and commit in one `git bundle` file.

    python scripts/backup_repo.py                     # into C:\\Users\\<you>\\ARVEX-backups, keep the last 7
    python scripts/backup_repo.py --dest D:\\backups --keep 14

A bundle is a full copy of the history that git can clone from, so the work survives even if the code
host is down or the account is locked: `git clone arvex-2026-10-28-0300.bundle ARVEX`. It holds only
what is committed; `.env`, `data/` and other git-ignored files are not in it.

Schedule it once a day with Windows Task Scheduler (see docs/SETUP_WINDOWS.md, "Daily backup").
"""

from __future__ import annotations

import argparse
import subprocess
import sys
from datetime import datetime
from pathlib import Path

REPO = Path(__file__).resolve().parents[1]
DEST = Path.home() / "ARVEX-backups"
KEEP = 7
PREFIX = "arvex-"


def bundle_name(now: datetime) -> str:
    return f"{PREFIX}{now:%Y-%m-%d-%H%M}.bundle"


def old_bundles(dest: Path, keep: int) -> list[Path]:
    """The bundles beyond the newest `keep`, by name (names sort by time). Other files are never touched."""
    bundles = sorted(p for p in dest.glob(f"{PREFIX}*.bundle") if p.is_file())
    return bundles[:-keep] if keep > 0 else []


def backup(repo: Path, dest: Path, keep: int, now: datetime) -> Path:
    """Write a new bundle, check it, then remove the oldest beyond `keep`. Raises if git fails."""
    dest.mkdir(parents=True, exist_ok=True)
    target = dest / bundle_name(now)
    partial = target.with_suffix(".partial")
    try:
        subprocess.run(["git", "-C", str(repo), "bundle", "create", str(partial), "--all"],
                       check=True, capture_output=True, text=True, timeout=600)
        subprocess.run(["git", "-C", str(repo), "bundle", "verify", str(partial)],
                       check=True, capture_output=True, text=True, timeout=600)
        partial.replace(target)  # only a verified bundle gets the real name, so a failed run never prunes good ones
    except BaseException:
        partial.unlink(missing_ok=True)  # a repo-sized leftover must not pile up day after day
        raise
    for old in old_bundles(dest, keep):
        try:
            old.unlink()
        except OSError as exc:  # a locked old file doesn't make the new backup a failure
            print(f"Couldn't remove the old backup {old.name} ({type(exc).__name__}); it stays for now.")
    return target


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--dest", type=Path, default=DEST, help=f"backup folder (default {DEST})")
    parser.add_argument("--keep", type=int, default=KEEP, help=f"how many bundles to keep (default {KEEP})")
    parser.add_argument("--repo", type=Path, default=REPO, help="the repo to back up (default: this one)")
    args = parser.parse_args(argv)
    try:
        target = backup(args.repo, args.dest, max(args.keep, 1), datetime.now())
    except (OSError, subprocess.SubprocessError) as err:
        detail = getattr(err, "stderr", "") or err
        print(f"Backup failed: {str(detail).strip()}", file=sys.stderr)
        return 1
    print(f"Backed up to {target} ({target.stat().st_size / 1_000_000:.1f} MB).")
    return 0


if __name__ == "__main__":
    sys.exit(main())
