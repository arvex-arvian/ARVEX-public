"""`gh label` and `gh release`."""

from __future__ import annotations

import argparse
import urllib.parse
from typing import Any

from .base import GhError, HttpError
from .client import Gitea
from .helpers import read_body, utc
from .output import emit
from .runfields import RELEASE_FIELDS, parse_fields, shape

# ---------------------------------------------------------------- labels and releases


def cmd_label(gitea: Gitea, args: argparse.Namespace) -> int:
    if args.action == "list":
        labels = sorted(gitea.labels().values(), key=lambda lb: lb["name"].lower())
        if args.json is not None:
            emit([{"name": lb["name"], "color": lb.get("color", "").lstrip("#"),
                   "description": lb.get("description", ""), "id": str(lb.get("id", ""))} for lb in labels], args)
        else:
            for lb in labels:
                print(f"{lb['name']}\t{lb.get('description', '')}\t#{lb.get('color', '').lstrip('#')}")
        return 0
    body: dict[str, Any] = {"name": args.name}
    if args.color:
        body["color"] = "#" + args.color.lstrip("#")
    if args.description is not None:
        body["description"] = args.description
    existing = gitea.labels().get(args.name)
    if existing is None:
        gitea.call("POST", gitea.r("labels"), body={"color": "#ededed", **body})
    elif args.force:
        gitea.call("PATCH", gitea.r(f"labels/{existing['id']}"), body=body)
    else:
        raise GhError(f"label with name \"{args.name}\" already exists; use `--force` to update its color and "
                      "description")
    return 0


def get_release(gitea: Gitea, tag: str) -> dict:
    try:
        return gitea.get(gitea.r(f"releases/tags/{urllib.parse.quote(tag, safe='')}"))
    except HttpError as err:
        if err.status == 404:
            raise GhError("release not found") from None
        raise


def cmd_release(gitea: Gitea, args: argparse.Namespace) -> int:
    if args.action == "list":
        found = [r for r in gitea.items(gitea.r("releases"), {"draft": "false"} if args.exclude_drafts else None,
                                        limit=args.limit) if not (args.exclude_drafts and r.get("draft"))]
        if args.json is not None:
            names = parse_fields(args.json, RELEASE_FIELDS)
            emit([shape(gitea, r, names, RELEASE_FIELDS) for r in found], args)
        else:
            for r in found:
                print(f"{r.get('name') or r.get('tag_name')}\t{r.get('tag_name')}\t{utc(r.get('published_at'))}")
        return 0
    if args.action == "view":
        rel = get_release(gitea, args.tag)
        if args.json is not None:
            emit(shape(gitea, rel, parse_fields(args.json, RELEASE_FIELDS), RELEASE_FIELDS), args)
        else:
            print(f"title:\t{rel.get('name', '')}\ntag:\t{rel.get('tag_name', '')}\nurl:\t{rel.get('html_url', '')}")
            print("--")
            print(rel.get("body") or "")
        return 0
    notes = read_body(args.notes, args.notes_file)
    if args.action == "create":
        body: dict[str, Any] = {"tag_name": args.tag, "name": args.title or args.tag, "body": notes or "",
                                "draft": bool(args.draft), "prerelease": bool(args.prerelease)}
        if args.target:
            body["target_commitish"] = args.target
        made = gitea.call("POST", gitea.r("releases"), body=body)
        print(made.get("html_url", ""))
        return 0
    rel = get_release(gitea, args.tag)  # edit
    patch: dict[str, Any] = {}
    if notes is not None:
        patch["body"] = notes
    if args.title is not None:
        patch["name"] = args.title
    if patch:
        gitea.call("PATCH", gitea.r(f"releases/{rel['id']}"), body=patch)
    print(rel.get("html_url", ""))
    return 0
