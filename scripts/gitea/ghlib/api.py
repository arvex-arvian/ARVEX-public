"""`gh api`: GitHub REST paths answered from Gitea's."""

from __future__ import annotations

import argparse
import json
import re
import sys
import urllib.parse
from typing import Any

from .api_routes import ROUTES, compare_files
from .base import GhError
from .client import Gitea
from .helpers import compat, link_next, log
from .lists import resolve_repo
from .output import jq
from .runs import key_values


def api_query(query: dict[str, str]) -> dict[str, str]:
    """GitHub query names as Gitea's."""
    out = {}
    for key, value in query.items():
        if key == "per_page":
            out["limit"] = value
        elif key == "creator":
            out["created_by"] = value
        elif key == "direction":
            continue
        elif key == "sort" and value in ("updated", "created"):
            if value == "updated":
                out["sort"] = "recentupdate"
        else:
            out[key] = value
    return out


def api_pages(gitea: Gitea, method: str, path: str, query: dict, body: Any, paginate: bool) -> list[Any] | bytes:
    """The answer to `gh api`, as a list of JSON pages, or raw bytes for non-JSON answers (logs, diffs)."""
    if path == "graphql":
        log("GraphQL has no Gitea equivalent; answering no data")
        return [{"data": None, "errors": [{"message": "GraphQL is not available on Gitea"}]}]
    m = re.match(r"^repos/([^/]+/[^/]+)(?:/(.*))?$", path)
    rest = m.group(2) or "" if m else None
    if m and rest is not None:
        for route in ROUTES:
            hit = re.fullmatch(route.pattern, rest)
            if not hit or route.method != method:
                continue
            if route.kind == "func":
                sub = Gitea(gitea.http, m.group(1))
                return [route.func(sub, hit)]
            if route.kind == "empty":
                log(f"{rest} has no Gitea equivalent; answering empty")
                return [route.empty]
            if route.kind == "missing":
                raise GhError(f"HTTP 404: Not Found ({rest} has no Gitea equivalent)")
            path = f"repos/{m.group(1)}/" + route.target.format(**hit.groupdict())
            break
        if re.fullmatch(r"compare/.+", rest):
            return [compare_files(gitea.call(method, path, api_query(query), body))]
        if re.fullmatch(r"actions/jobs/\d+/logs", rest) or re.fullmatch(r"pulls/\d+\.(diff|patch)", rest):
            return gitea.http.request(method, path, query, None).body
    pages = []
    q: dict[str, str] | None = api_query(query)
    while True:
        resp = gitea.http.request(method, path, q, body)
        ctype = resp.headers.get("content-type", "application/json")
        if "json" not in ctype and resp.body and not resp.body.lstrip().startswith((b"{", b"[")):
            return resp.body
        pages.append(resp.json())
        nxt = link_next(resp.headers) if paginate and method == "GET" else None
        if not nxt:
            return pages
        path, _, qs = nxt.partition("?")
        q = dict(urllib.parse.parse_qsl(qs))


def cmd_api(gitea: Gitea, args: argparse.Namespace) -> int:
    endpoint = args.endpoint
    endpoint = re.sub(r"^https?://[^/]+", "", endpoint).lstrip("/")
    endpoint = endpoint.split("api/v1/", 1)[-1] if endpoint.startswith("api/v1/") else endpoint
    if "{owner}" in endpoint or "{repo}" in endpoint:
        owner, name = resolve_repo(args).split("/")
        endpoint = endpoint.replace("{owner}", owner).replace("{repo}", name)
    path, _, qs = endpoint.partition("?")
    query = dict(urllib.parse.parse_qsl(qs, keep_blank_values=True))
    fields = key_values(args.raw_field, args.field)
    method = (args.method or ("POST" if fields else "GET")).upper()
    body: Any = None
    if fields:
        if method == "GET":
            query.update({k: v if isinstance(v, str) else json.dumps(v) for k, v in fields.items()})
        else:
            body = fields
    elif method in ("PUT", "POST", "PATCH"):
        body = {}
    if args.slurp and args.jq:
        raise GhError("the `--slurp` option is not supported with `--jq` or `--template`", 2)
    answer = api_pages(gitea, method, path, query, body, args.paginate)
    if args.silent:
        return 0
    if isinstance(answer, bytes):
        sys.stdout.buffer.write(answer)
        sys.stdout.flush()
        return 0
    pages = [compat(p) for p in answer]
    if args.jq:
        sys.stdout.write(jq(args.jq, pages))
    elif args.slurp:
        sys.stdout.write(json.dumps(pages) + "\n")
    else:
        for p in pages:
            if p is not None:
                sys.stdout.write(json.dumps(p) + "\n")
    return 0
