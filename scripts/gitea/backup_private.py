"""The encrypted half of the nightly backup, and the checks the restore uses (#1030). Standard library only.

backup.ps1 (2am, SYSTEM) runs:
    python backup_private.py running-jobs --gitea-db C:\\gitea\\data\\gitea.db   (before Gitea stops, #1455)
    python backup_private.py checkpoint --gitea-db C:\\gitea\\data\\gitea.db   (only once Gitea is stopped, #2357)
    python backup_private.py counts --gitea-db C:\\gitea\\data\\gitea.db --repos-dir C:\\gitea\\repos
    python backup_private.py night --config C:\\gitea\\backup.config.json --out C:\\gitea\\backups\\<day> --day <day>
        --repos N --issues N --repo-dirs N

`night` encrypts, with age and the public key only (no password needed at 2am):
    gitea-dump-<day>.zip      -> gitea-dump-<day>.zip.age
    *.bundle                  -> bundles-<day>.tar.age
    .env, data\\, C:\\gitea\\secrets, office-tools, dashboard, setup, Claude Code memory
                              -> arvex-private-<day>.tar.age (with manifest.json, the drill's reference)
Only `*.age` files go to Google Drive. Any problem: exit 1, so the night is FAILED and nothing is uploaded.

restore.ps1 runs `pick-day`, `check-hashes`, `extract`, `restore-db` and `drill`.
Output is paths, counts and problems only, never file contents: it ends up in the backup log.
"""

from __future__ import annotations

import argparse
import json
import subprocess  # noqa: F401  (kept reachable as `backup_private.subprocess`, as before the split)
import sys
from pathlib import Path

# Split (#1776): the shared parts are in backup_common.py, the 2am half in backup_night.py, the restore checks in
# backup_restore.py. They sit next to this file (C:\gitea and restore-kit hold all four) and are re-exported here.
sys.path.insert(0, str(Path(__file__).resolve().parent))  # loaded by file path, not as a package

from backup_common import (  # noqa: E402
    AGE_TIMEOUT,
    ARCHIVES,
    BIG_ARCHIVE,
    BUSY_TIMEOUT,
    JOB_RUNNING,
    NO_KEY,
    BackupError,
    Encrypt,
    age_encryptor,
    archive_names,
    gitea_counts,
    load_config,
    running_jobs,
    sha256,
    wal_checkpoint,
)
from backup_night import _files, _is_sqlite, _sqlite_copy, build_private_tar, night, private_sources  # noqa: E402
from backup_restore import (  # noqa: E402
    _read_manifest,
    check_hashes,
    data_present,
    drill_verdict,
    pick_day,
    restore_db,
    safe_extract,
)

__all__ = ["AGE_TIMEOUT", "ARCHIVES", "BIG_ARCHIVE", "BUSY_TIMEOUT", "JOB_RUNNING", "NO_KEY", "BackupError", "Encrypt",
           "_files", "_is_sqlite", "_read_manifest", "_sqlite_copy", "age_encryptor", "archive_names",
           "build_private_tar", "check_hashes", "data_present", "drill_verdict", "gitea_counts", "load_config", "main",
           "night", "pick_day", "private_sources", "restore_db", "running_jobs", "safe_extract", "sha256",
           "wal_checkpoint"]


def main(argv: list[str] | None = None) -> int:
    p = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    sub = p.add_subparsers(dest="cmd", required=True)
    c = sub.add_parser("counts")
    c.add_argument("--gitea-db", type=Path, required=True)
    c.add_argument("--repos-dir", type=Path, required=True)
    b = sub.add_parser("running-jobs")
    b.add_argument("--gitea-db", type=Path, required=True)
    w = sub.add_parser("checkpoint")
    w.add_argument("--gitea-db", type=Path, required=True)
    n = sub.add_parser("night")
    n.add_argument("--config", type=Path, required=True)
    n.add_argument("--out", type=Path, required=True)
    n.add_argument("--day", required=True)
    for key in ("repos", "issues", "repo-dirs"):
        n.add_argument(f"--{key}", type=int, required=True)
    d = sub.add_parser("pick-day")
    d.add_argument("--day")
    h = sub.add_parser("check-hashes")
    h.add_argument("--manifest", type=Path, required=True)
    h.add_argument("--dir", type=Path, required=True)
    x = sub.add_parser("extract")
    x.add_argument("--archive", type=Path, required=True)
    x.add_argument("--dest", type=Path, required=True)
    r = sub.add_parser("restore-db")
    r.add_argument("--sql", type=Path, required=True)
    r.add_argument("--db", type=Path, required=True)
    v = sub.add_parser("drill")
    v.add_argument("--manifest", type=Path, required=True)
    v.add_argument("--gitea-db", type=Path, required=True)
    v.add_argument("--repos-dir", type=Path, required=True)
    v.add_argument("--data-dir", type=Path, required=True)
    v.add_argument("--check-exit", type=int, required=True)
    args = p.parse_args(argv)
    try:
        if args.cmd == "running-jobs":
            try:
                ids = running_jobs(args.gitea_db)
            except BackupError as exc:
                print(f"PROBLEM: {exc}")
                return 2  # unknown, never "idle"
            print(json.dumps({"running": len(ids), "ids": ids}))
        elif args.cmd == "checkpoint":
            before, after = wal_checkpoint(args.gitea_db)
            print(f"WAL {before:g} MB before, {after:g} MB after")
        elif args.cmd == "counts":
            print(json.dumps(gitea_counts(args.gitea_db, args.repos_dir)))
        elif args.cmd == "night":
            counts = {"repos": args.repos, "issues": args.issues, "repo_dirs": args.repo_dirs}
            problems = night(load_config(args.config), args.out, args.day, counts)
            for problem in problems:
                print(f"PROBLEM: {problem}")
            return 1 if problems else 0
        elif args.cmd == "pick-day":
            day = pick_day(sys.stdin, args.day)
            if not day:
                print("PROBLEM: no backup day on Google Drive has all three archives")
                return 1
            print(day)
        elif args.cmd == "check-hashes":
            problems = check_hashes(_read_manifest(args.manifest), args.dir)
            for problem in problems:
                print(f"PROBLEM: {problem}")
            return 1 if problems else 0
        elif args.cmd == "extract":
            print(f"{safe_extract(args.archive, args.dest)} files")
        elif args.cmd == "restore-db":
            restore_db(args.sql, args.db)
        elif args.cmd == "drill":
            manifest = _read_manifest(args.manifest)
            try:
                restored = gitea_counts(args.gitea_db, args.repos_dir)
            except BackupError as exc:
                print(f"PROBLEM: {exc}")
                restored = {}
            passed, lines = drill_verdict(manifest, restored, data_present(manifest, args.data_dir), args.check_exit)
            print("\n".join(lines))
            return 0 if passed else 1
    except BackupError as exc:
        print(f"PROBLEM: {exc}")
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
