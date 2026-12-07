"""--json shaping for workflow runs and releases, and reading a --json field list."""

from __future__ import annotations

from .base import GhError
from .client import Gitea, Shaper
from .helpers import login, utc


def run_conclusion(run: dict) -> str:
    return (run.get("conclusion") or "") if run.get("status") == "completed" else ""


def _jobs(gitea: Gitea, run: dict) -> list[dict]:
    found = gitea.items(gitea.r(f"actions/runs/{run['id']}/jobs"), key="jobs")
    return [{"databaseId": j.get("id"), "name": j.get("name", ""), "status": j.get("status", ""),
             "conclusion": run_conclusion(j), "startedAt": utc(j.get("started_at")),
             "completedAt": utc(j.get("completed_at")), "url": j.get("html_url", ""),
             "steps": [{"name": s.get("name", ""), "number": s.get("number"), "status": s.get("status", ""),
                        "conclusion": run_conclusion(s), "startedAt": utc(s.get("started_at")),
                        "completedAt": utc(s.get("completed_at"))} for s in j.get("steps") or []]}
            for j in found]


def workflow_of(run: dict) -> str:
    return (run.get("path") or "").split("@", 1)[0]


def branch_of(run: dict) -> str:
    """The run's branch; Gitea leaves head_branch empty, but the path ends in @refs/heads/<branch>."""
    ref = (run.get("path") or "").partition("@")[2]
    if run.get("head_branch"):
        return run["head_branch"]
    if ref.startswith("refs/heads/"):
        return ref[len("refs/heads/"):]
    prs = run.get("pull_requests") or []
    return ((prs[0].get("head") or {}).get("ref") or "") if prs else ""


RUN_FIELDS: dict[str, Shaper] = {
    "databaseId": lambda g, r: r.get("id"),
    "number": lambda g, r: r.get("run_number"),
    "attempt": lambda g, r: r.get("run_attempt"),
    "displayTitle": lambda g, r: r.get("display_title", ""),
    "name": lambda g, r: g.workflow_names().get(workflow_of(r), workflow_of(r)),
    "workflowName": lambda g, r: g.workflow_names().get(workflow_of(r), workflow_of(r)),
    "status": lambda g, r: r.get("status", ""),
    "conclusion": lambda g, r: run_conclusion(r),
    "event": lambda g, r: r.get("event", ""),
    "headBranch": lambda g, r: branch_of(r),
    "headSha": lambda g, r: r.get("head_sha", ""),
    "createdAt": lambda g, r: utc(r.get("created_at")),
    "updatedAt": lambda g, r: utc(r.get("updated_at")),
    "startedAt": lambda g, r: utc(r.get("started_at")),
    "url": lambda g, r: r.get("html_url", ""),
    "jobs": _jobs,
}

RELEASE_FIELDS: dict[str, Shaper] = {
    "id": lambda g, r: str(r.get("id", "")),
    "tagName": lambda g, r: r.get("tag_name", ""),
    "name": lambda g, r: r.get("name", ""),
    "body": lambda g, r: r.get("body") or "",
    "isDraft": lambda g, r: bool(r.get("draft")),
    "isPrerelease": lambda g, r: bool(r.get("prerelease")),
    "createdAt": lambda g, r: utc(r.get("created_at")),
    "publishedAt": lambda g, r: utc(r.get("published_at")),
    "targetCommitish": lambda g, r: r.get("target_commitish", ""),
    "url": lambda g, r: r.get("html_url", ""),
    "author": lambda g, r: login(r.get("author")),
}


def parse_fields(spec: str, table: dict[str, Shaper]) -> list[str]:
    names = [f.strip() for f in spec.split(",") if f.strip()]
    unknown = [n for n in names if n not in table]
    if unknown or not names:
        first = f'Unknown JSON field: "{unknown[0]}"' if unknown else "Specify one or more comma-separated fields"
        raise GhError(f"{first}\nAvailable fields:\n  " + "\n  ".join(sorted(table)))
    return names


def shape(gitea: Gitea, item: dict, names: list[str], table: dict[str, Shaper]) -> dict:
    return {n: table[n](gitea, item) for n in names}
