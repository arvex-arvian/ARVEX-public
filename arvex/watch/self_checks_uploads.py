"""The self-check's upload count (#1303): role jobs whose cost record never reached Gitea as an artifact.

Every role job uploads an `office-cost-<cents>c-<run id>-<attempt>-<role>-<hex>` artifact, and the step may fail
without failing the job (`continue-on-error` in .github/actions/role/action.yml). So a failed upload made no noise:
the budget read low and no one noticed for weeks. The dashboard also reads each role job's cost from its log into a
cost cache (#1255, the file `office_dashboard.py --cost-cache` keeps). A run and role with a cost in its log and no
`office-cost-*` artifact is a failed upload: a run has one job per role, so one role's upload can fail while another's
works. All of them in the last UPLOAD_WINDOW are one problem, `upload_failed`, and the number is how many.
The cache has no attempt number, so a re-run attempt that saved its artifact covers an earlier one that didn't.
"""

from __future__ import annotations

import json
import re
from dataclasses import dataclass
from datetime import datetime, timedelta
from typing import Any, Final

from .office_checks import UNKNOWN, Problem, Result
from .office_read_base import _dicts, _time

UPLOADS: Final = "upload_failed"
UPLOAD_WINDOW: Final = timedelta(hours=24)
# The cost line is logged before the upload, which retries for minutes: a job this new may still be uploading.
UPLOAD_GRACE: Final = timedelta(minutes=15)
# refresh.ps1 rewrites the cache hourly; three missed refreshes and a quiet cache says nothing about new jobs.
CACHE_STALE: Final = timedelta(hours=3)
ROLE: Final = re.compile(r"[A-Za-z0-9_-]{1,64}")
COST_ARTIFACT: Final = re.compile(rf"office-cost-\d+c-(\d{{1,12}})-\d+-({ROLE.pattern})-[0-9a-f]{{6}}")
_RUN: Final = re.compile(r"\d{1,12}")


@dataclass(frozen=True)
class Uploads:
    """Role jobs whose log shows a cost (run id, role, when the job ended), the (run id, role) pairs that have a cost
    artifact, and when the dashboard last read every new job log (None: the cache doesn't say)."""

    logged: tuple[tuple[str, str, datetime], ...]
    saved: frozenset[tuple[str, str]]
    scanned: datetime | None = None


def parse_cost_cache(text: str) -> tuple[tuple[tuple[str, str, datetime], ...], datetime | None] | None:
    """The role jobs the dashboard's cost cache says logged a cost, and its `scanned` time. None if it isn't the
    cache's shape."""
    try:
        cache = json.loads(text)
    except ValueError:
        return None
    jobs = cache.get("jobs") if isinstance(cache, dict) else None
    if not isinstance(jobs, dict):
        return None
    logged = tuple((str(job["run"]), job["role"], at) for job in jobs.values()
                   if isinstance(job, dict) and job.get("cents") is not None and _RUN.fullmatch(str(job.get("run")))
                   and isinstance(job.get("role"), str) and ROLE.fullmatch(job["role"])
                   and (at := _time(job.get("at"))) is not None)
    return logged, _time(cache.get("scanned"))


def parse_saved_runs(answer: Any) -> frozenset[tuple[str, str]] | None:
    """The (run id, role) pairs with an `office-cost-*` artifact, from one page of /actions/artifacts."""
    artifacts = _dicts(answer, "artifacts")
    if artifacts is None:
        return None
    return frozenset((m.group(1), m.group(2)) for a in artifacts
                     if isinstance(a.get("name"), str) and (m := COST_ARTIFACT.fullmatch(a["name"])))


def check_uploads(uploads: Uploads | None, now: datetime) -> Result:
    """How many role jobs in the window logged a cost and saved no artifact. UNKNOWN when either side couldn't be
    read, or the cache hasn't been rewritten in CACHE_STALE: a stopped refresh would otherwise read as fine."""
    if uploads is None or uploads.scanned is None or not timedelta(0) <= now - uploads.scanned <= CACHE_STALE:
        return UNKNOWN
    failed = {(run, role) for run, role, at in uploads.logged
              if now - UPLOAD_WINDOW <= at <= now - UPLOAD_GRACE and (run, role) not in uploads.saved}
    return Problem(UPLOADS, False, len(failed)) if failed else None
