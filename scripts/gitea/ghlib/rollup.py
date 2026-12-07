"""A pull request's status check rollup, with the CI runs that `workflow run` started (#1246)."""

from __future__ import annotations

from typing import Any

from .base import PAGE, HttpError
from .client import Gitea
from .helpers import log, utc
from .runfields import run_conclusion


def _iso(value: Any) -> str:
    """An API time as a UTC "...Z" string, which sorts in time order, or "" if there is none."""
    when = utc(value)
    return when if isinstance(when, str) and when.endswith("Z") else ""


def _rollup(gitea: Gitea, pr: dict) -> list[dict]:
    sha = (pr.get("head") or {}).get("sha")
    if not sha:
        return []
    combined = gitea.get(gitea.r(f"commits/{sha}/status"), {"limit": str(PAGE)}) or {}
    statuses = combined.get("statuses") or []
    rows = [{"__typename": "StatusContext", "context": s.get("context", ""),
             "state": (s.get("status") or s.get("state") or "pending").upper(),
             "description": s.get("description", ""), "targetUrl": s.get("target_url", ""),
             "createdAt": utc(s.get("created_at")), "startedAt": utc(s.get("created_at"))}
            for s in statuses]
    found = _dispatched_ci(gitea, sha)
    if found is None:
        # The runs can't be read, so a newer dispatched failure may be hiding behind an older CI pass: that pass is
        # pending, never green, until the runs can be read again (#1246, lesson 15).
        return [{**r, "state": "PENDING"} if r["context"].startswith("CI / ") and r["state"] == "SUCCESS" else r
                for r in rows]
    dispatched, last = found
    if not dispatched:
        return rows
    # The newer CI result wins, so a dispatched failure after an older pass reads as red and a fixed re-run after an
    # older failure reads as green (#1246). On a tie the dispatched run wins: office-ci started it on purpose.
    ci_times = [max(_iso(s.get("created_at")), _iso(s.get("updated_at"))) for s in statuses
                if str(s.get("context", "")).startswith("CI / ")]
    if ci_times and max(ci_times) > last:
        return rows
    return [r for r in rows if not r["context"].startswith("CI / ")] + dispatched


def _dispatched_ci(gitea: Gitea, sha: str) -> tuple[list[dict], str] | None:
    """The newest CI run started with `workflow run` on this commit, as rollup rows, and its last activity ("" if
    unknown), or None if the runs can't be read. Gitea writes commit statuses for push and pull_request runs only, so
    without this a commit whose CI office-ci.yml started reads as "no checks reported", while the check-runs answer
    (made from the same jobs) says it is covered (#1246). Cancelled runs don't count: a commit whose only run was
    cancelled has no CI result."""
    try:
        runs = gitea.items(gitea.r("actions/workflows/ci.yml/runs"), {"head_sha": sha, "event": "workflow_dispatch"},
                           limit=PAGE, key="workflow_runs")
        runs = [r for r in runs if r.get("conclusion") != "cancelled"]
        if not runs:
            return [], ""
        run = max(runs, key=lambda r: r.get("id") or 0)
        jobs = gitea.items(gitea.r(f"actions/runs/{run['id']}/jobs"), key="jobs")
    except HttpError as err:
        log(f"could not read the CI runs on {sha} ({err})")
        return None
    # A CI commit status is written when its job ends, so the run is measured the same way, by its last activity:
    # a run that started first but failed last is the newer result.
    times = [_iso(run.get(k)) for k in ("started_at", "created_at", "updated_at")]
    times += [_iso(j.get(k)) for j in jobs for k in ("started_at", "completed_at")]
    return [{"__typename": "StatusContext", "context": f"CI / {j.get('name', '')} (workflow_dispatch)",
             "state": {"": "PENDING", "success": "SUCCESS"}.get(run_conclusion(j), "FAILURE"),
             "description": "", "targetUrl": j.get("html_url", ""),
             "createdAt": utc(j.get("started_at")), "startedAt": utc(j.get("started_at"))}
            for j in jobs], max(times)
