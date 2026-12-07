"""How `gh api` answers GitHub paths that Gitea has under another name, or not at all."""

from __future__ import annotations

import fnmatch
from collections.abc import Callable
from dataclasses import dataclass
from typing import Any

from .base import HttpError
from .client import Gitea
from .helpers import log, login, utc
from .runfields import run_conclusion, workflow_of

# ---------------------------------------------------------------- gh api


def check_runs(gitea: Gitea, sha: str) -> dict:
    """GitHub's check runs for a commit, made from the Actions jobs of the runs on that commit."""
    runs = gitea.items(gitea.r("actions/runs"), {"head_sha": sha}, limit=200, key="workflow_runs")
    out = []
    for run in runs:
        for job in gitea.items(gitea.r(f"actions/runs/{run['id']}/jobs"), key="jobs"):
            out.append({"id": job.get("id"), "name": job.get("name", ""), "head_sha": job.get("head_sha") or sha,
                        "status": job.get("status", ""), "conclusion": run_conclusion(job) or None,
                        "started_at": utc(job.get("started_at")), "completed_at": utc(job.get("completed_at")),
                        "html_url": job.get("html_url", ""), "app": {"slug": "github-actions"},
                        "run_id": run.get("id"), "workflow": workflow_of(run)})
    out.sort(key=lambda c: c["id"] or 0)
    return {"total_count": len(out), "check_runs": out}


def issue_events(gitea: Gitea, number: str) -> list[dict]:
    """GitHub-style issue events (labeled, unlabeled, renamed, ...) from Gitea's timeline."""
    out = []
    for t in gitea.items(gitea.r(f"issues/{number}/timeline")):
        kind = t.get("type", "")
        event: dict[str, Any] = {"id": t.get("id"), "actor": login(t.get("user")),
                                 "created_at": utc(t.get("created_at"))}
        if kind == "label":
            label = t.get("label") or {}
            event["event"] = "labeled" if (t.get("body") or "") == "1" else "unlabeled"
            event["label"] = {"name": label.get("name", ""), "color": label.get("color")}
        elif kind == "change_title":
            event.update(event="renamed", rename={"from": t.get("old_title", ""), "to": t.get("new_title", "")})
        else:
            event["event"] = {"close": "closed", "reopen": "reopened", "lock": "locked", "unlock": "unlocked",
                              "pull_push": "committed", "milestone": "milestoned"}.get(kind, kind)
        out.append(event)
    return out


def branch_rules(gitea: Gitea, branch: str) -> list[dict]:
    """GitHub's branch rules from Gitea's branch protections: the required status checks."""
    try:
        rules = gitea.get(gitea.r("branch_protections")) or []
    except HttpError as err:
        log(f"could not read branch protections ({err}); answering no rules")
        return []
    out = []
    for rule in rules:
        name = rule.get("rule_name") or rule.get("branch_name") or ""
        if (name == branch or fnmatch.fnmatchcase(branch, name)) and rule.get("enable_status_check"):
            out.append({"type": "required_status_checks", "parameters": {
                "required_status_checks": [{"context": c} for c in rule.get("status_check_contexts") or []]}})
    return out


def compare_files(answer: Any) -> Any:
    """Gitea's compare has no `files`; GitHub's does. Make it from the commits' files."""
    if isinstance(answer, dict) and "files" not in answer:
        seen: dict[str, dict] = {}
        for c in answer.get("commits") or []:
            for f in c.get("files") or []:
                seen.setdefault(f.get("filename", ""), {"filename": f.get("filename", ""), "status": f.get("status")})
        answer["files"] = list(seen.values())
    return answer


@dataclass
class Route:
    """How one GitHub path is answered. `kind`: pass (Gitea has it at `target`), func (made here),
    empty (no Gitea equivalent: an empty answer and a note) or missing (answer 404, as GitHub does when off)."""

    method: str
    pattern: str
    kind: str
    target: str = ""
    func: Callable[..., Any] | None = None
    empty: Any = None


ROUTES: list[Route] = [
    Route("GET", r"commits/(?P<sha>[^/]+)/check-runs", "func", func=lambda g, m: check_runs(g, m["sha"])),
    Route("GET", r"commits/(?P<sha>[^/]+)/check-suites", "empty", empty={"total_count": 0, "check_suites": []}),
    Route("GET", r"commits/(?P<ref>[^/]+)", "pass", "git/commits/{ref}"),
    Route("GET", r"issues/(?P<n>\d+)/events", "func", func=lambda g, m: issue_events(g, m["n"])),
    Route("GET", r"issues/(?P<n>\d+)/timeline", "func", func=lambda g, m: issue_events(g, m["n"])),
    Route("GET", r"rules/branches/(?P<branch>.+)", "func", func=lambda g, m: branch_rules(g, m["branch"])),
    Route("GET", r"pages(/.*)?", "missing"),
    Route("GET", r"deployments(/.*)?", "empty", empty=[]),
    Route("GET", r"environments(/.*)?", "empty", empty={"total_count": 0, "environments": []}),
    Route("GET", r"(code-scanning|secret-scanning|dependabot)/alerts(/.*)?", "empty", empty=[]),
    Route("GET", r"rulesets(/.*)?", "empty", empty=[]),
]
