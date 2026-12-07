"""What the office dashboard reads from Gitea's own database, opened read only (#1711): runners, job counts and the
closed earning tickets. Moved out of scripts/office_dashboard.py, which re-exports every name here. gh_pages and
WARNINGS are looked up on that module, where tests patch them."""

from __future__ import annotations

import os
import sqlite3
import sys
from contextlib import closing
from datetime import datetime
from pathlib import Path

from office_dashboard_base import dash
from office_dashboard_history import iso

try:
    from scripts import hq_jobs
except ImportError:  # run as a script: scripts/ is on the path
    import hq_jobs


def runner_counts(db_path: str, now: datetime) -> dict | None:
    """How many registered runners checked in during the last 3 minutes, from Gitea's own database, opened read
    only: its API lists runners to site admins alone, and the office token isn't one."""
    try:
        with closing(sqlite3.connect(f"{Path(db_path).as_uri()}?mode=ro", uri=True, timeout=5)) as db:
            rows = db.execute("SELECT name, last_online FROM action_runner "
                              "WHERE deleted IS NULL OR deleted = 0").fetchall()
    except sqlite3.Error:
        return None
    online = sorted(name for name, seen in rows if now.timestamp() - (seen or 0) < 180)
    return {"online": len(online), "total": len(rows), "names": online}


_IN_REPO = "JOIN repository repo ON repo.id = {}.repo_id WHERE lower(repo.owner_name) = ? AND repo.lower_name = ?"


def db_rows(db_path: str | None, sql: str, repo: str) -> list[tuple] | None:
    """Rows from Gitea's own database, opened read only, for `repo` ("owner/name"): one local query instead of many
    API pages while Gitea is busy (#1441). None when there is no database or it can't be read, said on stderr
    (handbook lesson 15), and the caller asks the API instead."""
    if not db_path:
        return None
    owner, _, name = repo.lower().partition("/")
    try:
        with closing(sqlite3.connect(f"{Path(db_path).as_uri()}?mode=ro", uri=True, timeout=5)) as db:
            if db.execute("SELECT 1 FROM repository WHERE lower(owner_name) = ? AND lower_name = ?",
                          (owner, name)).fetchone() is None:
                # A renamed or moved repo, or another Gitea's file: its rows would read as "none", not "unknown".
                print("Gitea's database has no such repository; asking the API instead", file=sys.stderr)
                return None
            return db.execute(sql, (owner, name)).fetchall()
    except sqlite3.Error as err:
        print(f"Gitea's database not read ({type(err).__name__}); asking the API instead", file=sys.stderr)
        return None


def job_total(db_path: str | None, repo: str) -> int | None:
    """How many Actions jobs the repo has, which the cost scan needs to find the API's last page."""
    # _IN_REPO is a constant; only the table alias is filled in here, and the repo name is a bound parameter.
    rows = db_rows(db_path, f"SELECT COUNT(*) FROM action_run_job j {_IN_REPO.format('j')}", repo)  # nosec B608
    return int(rows[0][0]) if rows else None


def closed_earning(db_path: str | None, repo: str) -> list[dict] | None:
    """Every closed earning ticket, shaped like the API's, for the earning tracks' counts (#856): this list only grows,
    so the API pages through more of it on every refresh."""
    # Same constant clause as above; nothing from outside reaches the SQL text.
    rows = db_rows(db_path, "SELECT i.\"index\", i.name FROM issue i JOIN issue_label il ON il.issue_id = i.id "  # nosec B608
                            "JOIN label l ON l.id = il.label_id " + _IN_REPO.format("i")
                   + " AND l.name = 'earning' AND i.is_closed = 1 AND i.is_pull = 0", repo)
    if rows is None:
        return None
    # Tickets copied over from GitHub are history, as in gh_pages().
    return [{"number": n, "title": title, "labels": [{"name": "earning"}]} for n, title in rows
            if not str(title).startswith("[GitHub")]


def earning_tickets(repo: str, db_path: str | None) -> list[dict]:
    """The closed earning tickets: from Gitea's database when it can be read, else from the API."""
    found = closed_earning(db_path, repo)
    return found if found is not None else dash().gh_pages(f"repos/{repo}/issues?state=closed&labels=earning")


def gitea_db_path(given: str | None) -> Path | None:
    """Gitea's database file: --gitea-db, else ARVEX_GITEA_DB, else where HQ's JOBS tab reads it. None when that file
    isn't there (#1438)."""
    path = Path(given or os.environ.get("ARVEX_GITEA_DB") or hq_jobs.GITEA_DB)
    try:
        return path.resolve() if path.is_file() else None
    except (OSError, ValueError):  # a path the system can't even look at
        return None


def job_counts(db_path: Path | None, now: datetime) -> dict | None:
    """Running and waiting jobs, counted from Gitea's database by the JOBS tab's own rules, so LIVE, MAP and SUMMARY
    show the numbers JOBS shows (#1438). The API's run lists stop at a page or 40 runs; this count doesn't."""
    if db_path is None:
        return None
    try:
        counts = hq_jobs.read_job_counts(db_path)
    except (sqlite3.Error, OSError, ValueError) as err:  # the page falls back to an estimate and says so
        dash().WARNINGS.append(f"Gitea's job counts couldn't be read ({type(err).__name__}): the totals are an "
                               "estimate.")
        return None
    return {**counts, "at": iso(now)}
