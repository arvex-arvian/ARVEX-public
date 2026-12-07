"""`gh issue`, and what issues and pull requests share: the plain view and label edits."""

from __future__ import annotations

import argparse
import importlib.util
from pathlib import Path
from typing import Any

from .base import GhError
from .client import Gitea
from .fields import ISSUE_FIELDS, _comments, _labels, _state
from .helpers import label_names, log, login, read_body, utc
from .lists import get_issue, list_issues
from .output import emit
from .runfields import parse_fields, shape

QUEUE_LABEL = "office-queue"


def print_item(gitea: Gitea, item: dict, kind: str, with_comments: bool) -> None:
    labels = ", ".join(lb["name"] for lb in _labels(item))
    lines = [f"title:\t{item.get('title', '')}", f"state:\t{_state(item)}",
             f"author:\t{(login(item.get('user')) or {}).get('login', '')}", f"labels:\t{labels}",
             f"comments:\t{item.get('comments', 0)}", f"number:\t{item.get('number')}",
             f"url:\t{item.get('html_url', '')}"]
    if kind == "pr":
        lines.insert(4, f"head:\t{(item.get('head') or {}).get('ref', '')}")
        lines.insert(5, f"base:\t{(item.get('base') or {}).get('ref', '')}")
    print("\n".join(lines))
    print("--")
    print(item.get("body") or "")
    if with_comments:
        for c in _comments(gitea, item):
            print("--")
            print(f"author:\t{c['author']['login'] if c['author'] else ''}\ncreated:\t{c['createdAt']}\n--")
            print(c["body"])


def edit_labels(gitea: Gitea, item: dict, add: list[str], remove: list[str]) -> None:
    number = item["number"]
    if add:
        missing = [n for n in add if n not in gitea.labels()]
        if missing:
            raise GhError(f"'{missing[0]}' not found")
        gitea.call("POST", gitea.r(f"issues/{number}/labels"), body={"labels": [gitea.labels()[n]["id"] for n in add]})
    present = {lb.get("name") for lb in item.get("labels") or []}
    for name in remove:
        if name not in gitea.labels():
            raise GhError(f"'{name}' not found")
        if name in present:
            gitea.call("DELETE", gitea.r(f"issues/{number}/labels/{gitea.labels()[name]['id']}"))


def cmd_issue(gitea: Gitea, args: argparse.Namespace) -> int:
    action = args.action
    if action == "list":
        found = list_issues(gitea, args)
        if args.json is not None:
            names = parse_fields(args.json, ISSUE_FIELDS)
            emit([shape(gitea, i, names, ISSUE_FIELDS) for i in found], args)
        else:
            for i in found:
                print(f"{i['number']}\t{_state(i)}\t{i.get('title', '')}\t"
                      f"{', '.join(lb['name'] for lb in _labels(i))}\t{utc(i.get('updated_at'))}")
        return 0
    if action == "view":
        item = get_issue(gitea, args.number)
        if args.json is not None:
            emit(shape(gitea, item, parse_fields(args.json, ISSUE_FIELDS), ISSUE_FIELDS), args)
        else:
            print_item(gitea, item, "issue", args.comments)
        return 0
    if action == "create":
        body: dict[str, Any] = {"title": args.title or "", "body": read_body(args.body, args.body_file) or ""}
        if not body["title"]:
            raise GhError("must provide --title", 2)
        labels = label_names(args.label)
        missing = [n for n in labels if n not in gitea.labels()]
        if missing:
            raise GhError(f"could not add label: '{missing[0]}' not found")
        if labels:
            body["labels"] = [gitea.labels()[n]["id"] for n in labels]
        milestone = default_milestone(gitea, labels, body["title"], body["body"])
        if milestone:
            body["milestone"] = milestone
        created = gitea.call("POST", gitea.r("issues"), body=body)
        print(created.get("html_url", ""))
        return 0
    item = get_issue(gitea, args.number)
    number = item["number"]
    if action == "comment":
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
        if patch:
            gitea.call("PATCH", gitea.r(f"issues/{number}"), body=patch)
        edit_labels(gitea, item, label_names(args.add_label), label_names(args.remove_label))
        print(item.get("html_url", ""))
    elif action == "close":
        if args.comment:
            gitea.call("POST", gitea.r(f"issues/{number}/comments"), body={"body": args.comment})
        if args.reason:
            log(f"Gitea keeps no close reason, so '{args.reason}' is not stored")
        gitea.call("PATCH", gitea.r(f"issues/{number}"), body={"state": "closed"})
    elif action == "reopen":
        gitea.call("PATCH", gitea.r(f"issues/{number}"), body={"state": "open"})
    elif action == "lock":
        gitea.call("PUT", gitea.r(f"issues/{number}/lock"), body={"lock_reason": args.reason or ""})
    elif action == "pin":
        gitea.call("POST", gitea.r(f"issues/{number}/pin"))
    return 0


def default_milestone(gitea: Gitea, labels: list[str], title: str, text: str) -> int | None:
    """The id of the milestone a new ticket gets (#1594), by the milestone guard's own rules (milestone_rules.py, next
    to gh, one folder up; use-gh.sh copies it along), so no ticket starts without one. None, never an error, when the
    rules file or the milestone isn't there: the guard places the ticket later."""
    path = Path(__file__).resolve().parent.parent / "milestone_rules.py"
    try:
        spec = importlib.util.spec_from_file_location("milestone_rules", path)
        rules = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(rules)
        name = rules.default_milestone(set(labels), title, text)
        if QUEUE_LABEL in labels:  # #2275: a queued ticket with no milestone never starts
            name = rules.queue_milestone(set(labels), name)
        if not name:
            return None
        found = gitea.call("GET", gitea.r("milestones"), {"state": "open", "limit": 50}) or []
        return next((m["id"] for m in found if m.get("title") == name and isinstance(m.get("id"), int)), None)
    except Exception:  # noqa: BLE001 - a milestone is only a hint; it must never stop the ticket being made
        return None
