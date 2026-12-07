"""Finding issues and pull requests: the repository, one by number or branch, and filtered lists."""

from __future__ import annotations

import argparse
import os
import subprocess

# gh's main() copies gh.MAX_SCAN onto this module on every run, so a patched cap reaches the lists.
# Code that calls these functions without going through main() gets this module's MAX_SCAN.
from .base import MAX_SCAN, TIMEOUT, GhError, HttpError
from .client import Gitea
from .helpers import author_matcher, label_names, log, parse_when
from .search import parse_search

# ---------------------------------------------------------------- issues


def resolve_repo(args: argparse.Namespace) -> str:
    repo = getattr(args, "repo", None) or os.environ.get("GITHUB_REPOSITORY", "")
    parts = [p for p in repo.strip().strip("/").split("/") if p]
    if len(parts) < 2:
        raise GhError("no repository: pass --repo owner/name or set GITHUB_REPOSITORY")
    return "/".join(parts[-2:])


def get_issue(gitea: Gitea, number: str) -> dict:
    try:
        return gitea.get(gitea.r(f"issues/{int(number)}"))
    except ValueError:
        raise GhError(f"invalid issue number: {number}") from None
    except HttpError as err:
        if err.status == 404:
            raise GhError(f"Could not resolve to an issue or pull request with the number of {number}.") from None
        raise


def get_pr(gitea: Gitea, number: str | None) -> dict:
    """A PR by number, by head branch, or (no argument) the open PR of the checked-out branch."""
    text = str(number or "").strip().lstrip("#")
    if not text.isdigit():
        branch = text or current_branch()
        if not branch:
            raise GhError("could not tell which pull request; pass its number")
        for pr in gitea.walk(gitea.r("pulls"), {"state": "open"}):
            if (pr.get("head") or {}).get("ref") == branch:
                return pr
        raise GhError(f'no pull requests found for branch "{branch}"')
    try:
        return gitea.get(gitea.r(f"pulls/{int(text)}"))
    except HttpError as err:
        if err.status == 404:
            raise GhError(f"Could not resolve to a PullRequest with the number of {number}.") from None
        raise


def list_issues(gitea: Gitea, args: argparse.Namespace) -> list[dict]:
    search = parse_search(args.search)
    state = search.state or args.state
    query = {"type": "issues", "state": "all" if state == "all" else state}
    labels = label_names(args.label)
    found: list[dict] = []
    if args.limit <= 0:
        return found
    if labels:
        # Gitea ignores a filter for a label that doesn't exist and returns every issue (the office read that
        # as "paused" for hours, #1173). So a missing label means no match, with no issue call at all.
        # Repo labels only: an org-level label would read as missing (ARVEX has none).
        known = gitea.labels()
        if any(lb not in known for lb in labels):
            return found
        query["labels"] = ",".join(labels)
    since = search.since()
    if since:
        query["since"] = since.strftime("%Y-%m-%dT%H:%M:%SZ")
    by_author = author_matcher(args.author)

    def keep(i: dict) -> bool:
        names = {lb.get("name") for lb in i.get("labels") or []}
        return all(lb in names for lb in labels) and search.matches(i) and by_author(i)

    for seen, item in enumerate(gitea.walk(gitea.r("issues"), query), 1):
        if keep(item):
            found.append(item)
            if len(found) >= args.limit:
                break
        if seen >= MAX_SCAN:
            log(f"stopped after reading {MAX_SCAN} issues; the list may be incomplete")
            break
    return found


def list_prs(gitea: Gitea, args: argparse.Namespace) -> list[dict]:
    search = parse_search(args.search)
    state = search.state or args.state
    query = {"state": {"merged": "closed", "all": "all"}.get(state, state)}
    labels = label_names(args.label)
    since = search.since()
    by_author = author_matcher(args.author)

    def keep(p: dict) -> bool:
        if state == "merged" and not p.get("merged"):
            return False
        if not by_author(p):
            return False
        if args.head and (p.get("head") or {}).get("ref") != args.head:
            return False
        if args.base and (p.get("base") or {}).get("ref") != args.base:
            return False
        names = {lb.get("name") for lb in p.get("labels") or []}
        return all(lb in names for lb in labels) and search.matches(p)

    # Pull lists can't filter by update time on Gitea, so with a since-date read them recently updated first.
    if since:
        query["sort"] = "recentupdate"

    def past(p: dict) -> bool:
        return bool(since) and (parse_when(p.get("updated_at") or "") or since) < since

    found: list[dict] = []
    if args.limit <= 0:
        return found
    for seen, item in enumerate(gitea.walk(gitea.r("pulls"), query), 1):
        if past(item):
            break
        if keep(item):
            found.append(item)
            if len(found) >= args.limit:
                break
        if seen >= MAX_SCAN:
            log(f"stopped after reading {MAX_SCAN} pull requests; the list may be incomplete")
            break
    return found


def current_branch() -> str:
    try:
        done = subprocess.run(["git", "rev-parse", "--abbrev-ref", "HEAD"], capture_output=True, text=True,
                              timeout=TIMEOUT)
    except (OSError, subprocess.SubprocessError):
        return ""
    name = done.stdout.strip() if done.returncode == 0 else ""
    return "" if name == "HEAD" else name
