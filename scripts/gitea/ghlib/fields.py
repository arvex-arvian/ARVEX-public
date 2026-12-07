"""--json shaping for issues and pull requests: GitHub's field names on Gitea's answers."""

from __future__ import annotations

from .client import Gitea, Shaper
from .helpers import login, utc
from .rollup import _rollup

# ---------------------------------------------------------------- --json shaping


def _state(item: dict) -> str:
    if item.get("merged") or (item.get("pull_request") or {}).get("merged"):
        return "MERGED"
    return "OPEN" if item.get("state") == "open" else "CLOSED"


def _labels(item: dict) -> list[dict]:
    return [{"id": str(lb.get("id", "")), "name": lb.get("name", ""), "color": lb.get("color", ""),
             "description": lb.get("description", "")} for lb in item.get("labels") or []]


def _milestone(item: dict) -> dict | None:
    m = item.get("milestone")
    return {"number": m.get("id"), "title": m.get("title", ""), "description": m.get("description", ""),
            "dueOn": utc(m.get("due_on"))} if m else None


def _comments(gitea: Gitea, item: dict) -> list[dict]:
    count = item.get("comments")
    if isinstance(count, int) and count == 0:
        return []
    found = gitea.items(gitea.r(f"issues/{item['number']}/comments"))
    return [{"id": str(c.get("id", "")), "author": login(c.get("user")), "body": c.get("body", ""),
             "createdAt": utc(c.get("created_at")), "updatedAt": utc(c.get("updated_at")),
             "url": c.get("html_url", "")} for c in found]


def _mergeable(pr: dict) -> str:
    if pr.get("state") != "open":
        return "UNKNOWN"
    return "MERGEABLE" if pr.get("mergeable") else "CONFLICTING"


def _merge_state(pr: dict) -> str:
    if pr.get("state") != "open":
        return "UNKNOWN"
    if pr.get("draft"):
        return "DRAFT"
    return "CLEAN" if pr.get("mergeable") else "DIRTY"


def _commits(gitea: Gitea, pr: dict) -> list[dict]:
    found = gitea.items(gitea.r(f"pulls/{pr['number']}/commits"), {"stat": "false", "files": "false",
                                                                     "verification": "false"})
    out = []
    for c in found:
        info = c.get("commit") or {}
        message = info.get("message") or ""
        out.append({"oid": c.get("sha", ""), "messageHeadline": message.split("\n", 1)[0],
                    "messageBody": message.split("\n", 1)[1].strip() if "\n" in message else "",
                    "authoredDate": utc((info.get("author") or {}).get("date")),
                    "committedDate": utc((info.get("committer") or {}).get("date"))})
    return out


def _files(gitea: Gitea, pr: dict) -> list[dict]:
    return [{"path": f.get("filename", ""), "additions": f.get("additions", 0), "deletions": f.get("deletions", 0)}
            for f in gitea.items(gitea.r(f"pulls/{pr['number']}/files"))]


COMMON: dict[str, Shaper] = {
    "number": lambda g, i: i.get("number"),
    "id": lambda g, i: str(i.get("id", "")),
    "title": lambda g, i: i.get("title", ""),
    "body": lambda g, i: i.get("body") or "",
    "state": lambda g, i: _state(i),
    "author": lambda g, i: login(i.get("user")),
    "labels": lambda g, i: _labels(i),
    "milestone": lambda g, i: _milestone(i),
    "assignees": lambda g, i: [login(a) for a in i.get("assignees") or []],
    "comments": _comments,
    "createdAt": lambda g, i: utc(i.get("created_at")),
    "updatedAt": lambda g, i: utc(i.get("updated_at")),
    "closedAt": lambda g, i: utc(i.get("closed_at")),
    "closed": lambda g, i: i.get("state") == "closed",
    "locked": lambda g, i: bool(i.get("is_locked")),
    "url": lambda g, i: i.get("html_url", ""),
}

ISSUE_FIELDS: dict[str, Shaper] = {
    **COMMON,
    # Gitea keeps no close reason, so every closed issue reads as completed.
    "stateReason": lambda g, i: "COMPLETED" if i.get("state") == "closed" else "",
    "isPinned": lambda g, i: bool(i.get("pin_order")),
}

PR_FIELDS: dict[str, Shaper] = {
    **COMMON,
    "isDraft": lambda g, p: bool(p.get("draft")),
    "headRefName": lambda g, p: (p.get("head") or {}).get("ref", ""),
    "headRefOid": lambda g, p: (p.get("head") or {}).get("sha", ""),
    "headRepository": lambda g, p: {"name": ((p.get("head") or {}).get("repo") or {}).get("name", "")},
    "headRepositoryOwner": lambda g, p: login(((p.get("head") or {}).get("repo") or {}).get("owner")),
    "isCrossRepository": lambda g, p: (p.get("head") or {}).get("repo_id") != (p.get("base") or {}).get("repo_id"),
    "baseRefName": lambda g, p: (p.get("base") or {}).get("ref", ""),
    "mergeable": lambda g, p: _mergeable(p),
    "mergeStateStatus": lambda g, p: _merge_state(p),
    # Gitea's API doesn't show a scheduled auto-merge.
    "autoMergeRequest": lambda g, p: None,
    "mergedAt": lambda g, p: utc(p.get("merged_at")),
    "mergedBy": lambda g, p: login(p.get("merged_by")),
    "mergeCommit": lambda g, p: {"oid": p["merge_commit_sha"]} if p.get("merge_commit_sha") else None,
    "additions": lambda g, p: p.get("additions"),
    "deletions": lambda g, p: p.get("deletions"),
    "changedFiles": lambda g, p: p.get("changed_files"),
    "commits": _commits,
    "statusCheckRollup": _rollup,
    "files": _files,
}
