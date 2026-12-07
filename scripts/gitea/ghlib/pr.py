"""`gh pr`."""

from __future__ import annotations

import argparse
import sys
import urllib.parse
from typing import Any

from .base import GhError, HttpError
from .client import Gitea
from .fields import PR_FIELDS, _state
from .helpers import label_names, log, read_body
from .issue import edit_labels, print_item
from .lists import current_branch, get_pr, list_prs
from .output import emit
from .rollup import _rollup
from .runfields import parse_fields, shape

# ---------------------------------------------------------------- pull requests


def check_lines(gitea: Gitea, pr: dict) -> tuple[list[tuple[str, str, str]], str]:
    """(name, bucket, url) per status on the PR's head, and the overall bucket: pass, fail or pending."""
    rows = []
    for s in _rollup(gitea, pr):
        state = s["state"].lower()
        bucket = {"success": "pass", "pending": "pending", "warning": "pass"}.get(state, "fail")
        rows.append((s["context"], bucket, s["targetUrl"]))
    if any(b == "fail" for _, b, _ in rows):
        return rows, "fail"
    # No CI row (its only run was cancelled, or only other checks reported) is no CI result yet, never a pass (#1246).
    if any(b == "pending" for _, b, _ in rows) or not any(name.startswith("CI / ") for name, _, _ in rows):
        return rows, "pending"
    return rows, "pass"


def cmd_pr(gitea: Gitea, args: argparse.Namespace) -> int:
    action = args.action
    if action == "list":
        found = list_prs(gitea, args)
        if args.json is not None:
            names = parse_fields(args.json, PR_FIELDS)
            emit([shape(gitea, p, names, PR_FIELDS) for p in found], args)
        else:
            for p in found:
                print(f"{p['number']}\t{p.get('title', '')}\t{(p.get('head') or {}).get('ref', '')}\t{_state(p)}")
        return 0
    if action == "create":
        head = args.head or current_branch()
        if not head:
            raise GhError("could not tell the head branch; pass --head", 2)
        body = {"title": args.title or "", "body": read_body(args.body, args.body_file) or "", "head": head,
                "base": args.base or gitea.default_branch()}
        if not body["title"]:
            raise GhError("must provide --title", 2)
        created = gitea.call("POST", gitea.r("pulls"), body=body)
        print(created.get("html_url", ""))
        return 0
    pr = get_pr(gitea, args.number)
    number = pr["number"]
    if action == "view":
        if args.json is not None:
            emit(shape(gitea, pr, parse_fields(args.json, PR_FIELDS), PR_FIELDS), args)
        else:
            print_item(gitea, pr, "pr", args.comments)
    elif action == "comment":
        text = read_body(args.body, args.body_file)
        if text is None:
            raise GhError("must provide --body or --body-file", 2)
        made = gitea.call("POST", gitea.r(f"issues/{number}/comments"), body={"body": text})
        print(made.get("html_url", ""))
    elif action == "edit":
        patch: dict[str, Any] = {}
        if args.title is not None:
            patch["title"] = args.title
        text = read_body(args.body, args.body_file)
        if text is not None:
            patch["body"] = text
        if args.base:
            patch["base"] = args.base
        if patch:
            gitea.call("PATCH", gitea.r(f"pulls/{number}"), body=patch)
        edit_labels(gitea, pr, label_names(args.add_label), label_names(args.remove_label))
        print(pr.get("html_url", ""))
    elif action == "diff":
        if args.name_only:
            print("\n".join(f.get("filename", "") for f in gitea.items(gitea.r(f"pulls/{number}/files"))))
        else:
            sys.stdout.write(gitea.raw(gitea.r(f"pulls/{number}.diff")).decode("utf-8", "replace"))
    elif action == "checks":
        rows, overall = check_lines(gitea, pr)
        if not rows:
            raise GhError(f"no checks reported on the '{(pr.get('head') or {}).get('ref', '')}' branch")
        for name, bucket, url in rows:
            print(f"{name}\t{bucket}\t0\t{url}")
        return {"fail": 1, "pending": 8}.get(overall, 0)
    elif action == "merge":
        if pr.get("merged"):
            raise GhError(f"Pull request #{number} was already merged")
        style = "squash" if args.squash else "rebase" if args.rebase else "merge"
        body: dict[str, Any] = {"Do": style, "delete_branch_after_merge": bool(args.delete_branch)}
        if args.body is not None:
            body["merge_message_field"] = args.body
        if args.subject is not None:
            body["merge_title_field"] = args.subject
        if args.match_head_commit:
            body["head_commit_id"] = args.match_head_commit
        if args.auto:
            body["merge_when_checks_succeed"] = True
        gitea.call("POST", gitea.r(f"pulls/{number}/merge"), body=body)
    elif action == "close":
        if args.comment:
            gitea.call("POST", gitea.r(f"issues/{number}/comments"), body={"body": args.comment})
        gitea.call("PATCH", gitea.r(f"pulls/{number}"), body={"state": "closed"})
        head = pr.get("head") or {}
        if args.delete_branch and head.get("repo_id") == (pr.get("base") or {}).get("repo_id") and head.get("ref"):
            try:
                gitea.call("DELETE", gitea.r(f"branches/{urllib.parse.quote(head['ref'], safe='')}"))
            except HttpError as err:
                log(f"closed #{number} but could not delete {head['ref']} ({err})")
    elif action == "reopen":
        gitea.call("PATCH", gitea.r(f"pulls/{number}"), body={"state": "open"})
    return 0
