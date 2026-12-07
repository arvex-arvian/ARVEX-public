"""The JOBS tab's job rows (#1336): Gitea's database read only, and each row shaped into what the page shows.
scripts/hq_jobs.py re-exports these names (moved here in #1851); its callers look them up there.

Standard library only, like hq_jobs.py: `serve.py` runs on a plain Python and has nothing else installed.
"""

from __future__ import annotations

import json
import os
import re
import sqlite3
import sys
from collections.abc import Iterable, Mapping
from contextlib import closing
from pathlib import Path
from typing import Any

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from hq_jobs_redact import redact_line  # noqa: E402

OWNER, REPO = "arvex", "ARVEX"

DB_TIMEOUT_S = 3
QUERY_ROWS = 300  # job rows read in one go, running ones first
LIST_ROWS = 60  # rows shown per list; the counts stay true
NAME_CHARS = 80

# Gitea's job status numbers (action_run_job.status). 7 and 9 both mean it waits for jobs it `needs`.
RUNNING, QUEUED = 6, 5
BLOCKED = (7, 9)
FINISHED = (1, 2, 3, 4)  # success, failure, cancelled, skipped

_MATRIX = re.compile(r"\s*\(map\[.*\]\)\s*$")
_MATRIX_NUMBER = re.compile(r"\bnumber:(\d{1,9})\b")
_OFFICE_TITLE = re.compile(r"^Office #(\d{1,9})\b")
_PR_TITLE = re.compile(r"\bPR #(\d{1,9})\b")

# The star import in hq_jobs.py takes these, underscore names too.
__all__ = ["BLOCKED", "COUNTS_QUERY", "DB_TIMEOUT_S", "FINISHED", "JOBS_QUERY", "LIST_ROWS", "NAME_CHARS", "OWNER",
           "QUERY_ROWS", "QUEUED", "REPO", "RUNNING", "_MATRIX", "_MATRIX_NUMBER", "_OFFICE_TITLE", "_PR_TITLE",
           "_UNFINISHED_ARGS", "_UNFINISHED_FROM", "_UNFINISHED_WHERE", "_number", "_part", "_payload", "_wants",
           "job_label", "job_ref", "read_job_counts", "read_job_rows", "read_job_status", "shape_job", "shape_jobs"]


def job_label(name: str) -> str:
    """The job's role or name: `fix (map[head:3cfc... number:1309])` is the `fix` job."""
    return redact_line(_MATRIX.sub("", name))[:NAME_CHARS]


def _number(value: Any) -> int | None:
    text = str(value) if isinstance(value, (int, str)) and not isinstance(value, bool) else ""
    return int(text) if re.fullmatch(r"[0-9]{1,9}", text) else None


def _payload(text: Any) -> dict[str, Any]:
    try:
        data = json.loads(text)
    except (TypeError, ValueError):
        return {}
    return data if isinstance(data, dict) else {}


def _part(data: Mapping[str, Any], key: str) -> dict[str, Any]:
    value = data.get(key)
    return value if isinstance(value, dict) else {}


def job_ref(name: str, title: str, payload_text: Any) -> tuple[str | None, int | None]:
    """The ticket or PR a job works on, as ("ticket" | "PR", number), or (None, None).

    A dispatched run's title is only the newest commit on main, so it says nothing about the job unless it's one of
    the office's own titles ("Office #12", "Review desk on PR #34"). The job's matrix name and the run's event say more.
    """
    matrix = _MATRIX_NUMBER.search(name)
    if matrix:
        return ("PR" if "head:" in name else "ticket"), int(matrix[1])
    payload = _payload(payload_text)
    inputs = _part(payload, "inputs")
    pull, issue = _part(payload, "pull_request"), _part(payload, "issue")
    found = (("PR", _number(inputs.get("pr_number"))), ("ticket", _number(inputs.get("issue_number"))),
             ("PR", _number(pull.get("number"))),
             ("PR" if payload.get("is_pull") or issue.get("pull_request") else "ticket", _number(issue.get("number"))))
    for kind, number in found:
        if number is not None:
            return kind, number
    for text in (str(title or ""), str(_part(payload, "workflow_run").get("display_title") or "")):
        for kind, pattern in (("ticket", _OFFICE_TITLE), ("PR", _PR_TITLE)):
            match = pattern.search(text)
            if match:
                return kind, int(match[1])
    return None, None


def _wants(runs_on: Any) -> str:
    """The runner labels a job asks for, as text: a job stuck on `macos-latest` should say so."""
    try:
        labels = json.loads(runs_on)
    except (TypeError, ValueError):
        return ""
    return redact_line(", ".join(str(label) for label in labels))[:NAME_CHARS] if isinstance(labels, list) else ""


def shape_job(row: Mapping[str, Any], now: float) -> dict[str, Any]:
    """One database row as the page shows it. Only these fields ever leave the server."""
    status = row["status"]
    state = "running" if status == RUNNING else "queued" if status == QUEUED else "blocked"
    since = (row["started"] or row["created"] or now) if state == "running" else (row["created"] or now)
    kind, number = job_ref(row["name"] or "", row["title"] or "", row["event_payload"])
    workflow = re.sub(r"\.ya?ml$", "", str(row["workflow_id"] or ""))
    return {"id": int(row["id"]), "state": state, "kind": kind, "number": number, "job": job_label(row["name"] or ""),
            "workflow": redact_line(workflow)[:NAME_CHARS],
            "runner": redact_line(str(row["runner"] or ""))[:NAME_CHARS],
            "wants": _wants(row["runs_on"]), "minutes": max(0, int(now - since) // 60)}


def shape_jobs(rows: Iterable[Mapping[str, Any]], now: float) -> dict[str, Any]:
    """The whole reply: the longest-running first, then jobs waiting for a runner, then jobs waiting on other jobs."""
    jobs = [shape_job(row, now) for row in rows]
    running = sorted((j for j in jobs if j["state"] == "running"), key=lambda j: (-j["minutes"], j["id"]))
    waiting = sorted((j for j in jobs if j["state"] != "running"),
                     key=lambda j: (j["state"] != "queued", -j["minutes"], j["id"]))
    return {"ok": True, "running": running[:LIST_ROWS], "waiting": waiting[:LIST_ROWS],
            "counts": {"running": len(running), "waiting": len(waiting)}}


# A reusable-workflow caller is left out: it has no runner or log of its own, and its real jobs are listed. The `+`
# keeps SQLite on the status index: nearly every job in Gitea's history has the caller column at 0, so that column's
# own index walks them all (160 ms a read on the real database, against 3 to 20 ms).
_UNFINISHED_FROM = """
    FROM action_run_job j
    JOIN action_run r ON r.id = j.run_id
    JOIN repository repo ON repo.id = j.repo_id"""
_UNFINISHED_WHERE = """
    WHERE j.status IN (?, ?, ?, ?) AND +j.is_reusable_caller = 0 AND repo.owner_name = ? AND repo.name = ?"""
_UNFINISHED_ARGS = (RUNNING, QUEUED, *BLOCKED, OWNER, REPO)
JOBS_QUERY = f"""
    SELECT j.id, j.name, j.status, j.started, j.created, j.runs_on,
           r.workflow_id, r.title, r.event_payload, runner.name AS runner{_UNFINISHED_FROM}
    LEFT JOIN action_task t ON t.id = j.task_id
    LEFT JOIN action_runner runner ON runner.id = t.runner_id{_UNFINISHED_WHERE}
    ORDER BY j.status = ? DESC, j.id DESC LIMIT ?"""
# The same jobs counted, with no row limit, for the office dashboard's totals (#1438).
COUNTS_QUERY = f"SELECT j.status = ? AS running, COUNT(*){_UNFINISHED_FROM}{_UNFINISHED_WHERE} GROUP BY 1"


def read_job_rows(db_path: Path, limit: int = QUERY_ROWS) -> list[dict[str, Any]]:
    """The unfinished jobs of arvex/ARVEX, running ones first. Raises sqlite3.Error when the database can't be read."""
    with closing(sqlite3.connect(f"{db_path.as_uri()}?mode=ro", uri=True, timeout=DB_TIMEOUT_S)) as db:
        db.row_factory = sqlite3.Row
        return [dict(row) for row in db.execute(JOBS_QUERY, (*_UNFINISHED_ARGS, RUNNING, limit))]


def read_job_counts(db_path: Path) -> dict[str, int]:
    """How many of the jobs read_job_rows lists are running and waiting, all of them: no row limit.
    Raises sqlite3.Error when the database can't be read."""
    with closing(sqlite3.connect(f"{db_path.as_uri()}?mode=ro", uri=True, timeout=DB_TIMEOUT_S)) as db:
        found = dict(db.execute(COUNTS_QUERY, (RUNNING, *_UNFINISHED_ARGS)).fetchall())
    return {"running": found.get(1, 0), "waiting": found.get(0, 0)}


def read_job_status(db_path: Path, job_id: int) -> int | None:
    """Gitea's status number for one job, or None if it has no such job."""
    with closing(sqlite3.connect(f"{db_path.as_uri()}?mode=ro", uri=True, timeout=DB_TIMEOUT_S)) as db:
        row = db.execute("SELECT status FROM action_run_job WHERE id = ?", (job_id,)).fetchone()
    return row[0] if row else None
