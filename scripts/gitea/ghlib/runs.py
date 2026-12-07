"""`gh run` and `gh workflow run`."""

from __future__ import annotations

import argparse
import json
import re
import sys
from typing import Any

from .base import GhError, HttpError
from .client import Gitea
from .helpers import compare, parse_when, split_range, utc
from .output import emit
from .runfields import RUN_FIELDS, _jobs, branch_of, parse_fields, run_conclusion, shape


def list_runs(gitea: Gitea, args: argparse.Namespace) -> list[dict]:
    path = gitea.r("actions/runs")
    if args.workflow:
        path = gitea.r(f"actions/workflows/{gitea.workflow_file(args.workflow)}/runs")
    query: dict[str, str] = {}
    if args.status:
        query["status"] = args.status
    if args.branch:
        query["branch"] = args.branch
    if args.event:
        query["event"] = args.event
    op, since = split_range(args.created) if args.created else (">=", None)
    if args.created and since is None:
        raise GhError(f"could not read the date in --created {args.created!r}")

    def too_old(run: dict) -> bool:  # runs come newest first
        return since is not None and op in (">=", ">") and not compare(op, parse_when(run.get("created_at", "")),
                                                                        since)

    def keep(run: dict) -> bool:
        if since is not None and not compare(op, parse_when(run.get("created_at", "")), since):
            return False
        return not args.status or args.status in (run.get("status"), run_conclusion(run))

    found = [r for r in gitea.items(path, query, limit=max(args.limit * 5, 200), key="workflow_runs", stop=too_old)
             if keep(r)]
    return found[:args.limit]


def cmd_run(gitea: Gitea, args: argparse.Namespace) -> int:
    if args.action == "list":
        runs = list_runs(gitea, args)
        if args.json is not None:
            names = parse_fields(args.json, RUN_FIELDS)
            emit([shape(gitea, r, names, RUN_FIELDS) for r in runs], args)
        else:
            for r in runs:
                print("\t".join([r.get("status", ""), run_conclusion(r), r.get("display_title", ""),
                                 RUN_FIELDS["workflowName"](gitea, r), branch_of(r), r.get("event", ""),
                                 str(r.get("id")), utc(r.get("created_at")) or ""]))
        return 0
    try:
        run_id = int(args.run_id)
    except ValueError:
        raise GhError(f"invalid run id: {args.run_id}", 2) from None
    try:
        run = gitea.get(gitea.r(f"actions/runs/{run_id}"))
    except HttpError as err:
        if err.status == 404:
            raise GhError(f"could not find any workflow run with ID {run_id}") from None
        raise
    if args.action == "view":
        if args.json is not None:
            emit(shape(gitea, run, parse_fields(args.json, RUN_FIELDS), RUN_FIELDS), args)
        elif args.log_failed or args.log:
            for job in _jobs(gitea, run):
                if args.log or job["conclusion"] in ("failure", "timed_out", "cancelled"):
                    text = gitea.raw(gitea.r(f"actions/jobs/{job['databaseId']}/logs")).decode("utf-8", "replace")
                    for line in text.splitlines():
                        print(f"{job['name']}\t{line}")
        else:
            print(f"{RUN_FIELDS['workflowName'](gitea, run)} #{run.get('run_number')}: {run.get('display_title', '')}")
            print(f"status:\t{run.get('status', '')} {run_conclusion(run)}\nurl:\t{run.get('html_url', '')}")
            for job in _jobs(gitea, run):
                print(f"{job['name']}\t{job['status']}\t{job['conclusion']}")
        return 0
    # rerun
    if args.job:
        gitea.call("POST", gitea.r(f"actions/runs/{run_id}/jobs/{int(args.job)}/rerun"))
    elif args.failed:
        gitea.call("POST", gitea.r(f"actions/runs/{run_id}/rerun-failed-jobs"))
    else:
        gitea.call("POST", gitea.r(f"actions/runs/{run_id}/rerun"))
    return 0


def typed(value: str) -> Any:
    """-F value typing, as gh does: true/false/null, integers, @file contents; else the string."""
    if value in ("true", "false"):
        return value == "true"
    if value == "null":
        return None
    if re.fullmatch(r"-?\d+", value):
        return int(value)
    if value.startswith("@"):
        path = value[1:]
        try:
            return sys.stdin.read() if path == "-" else open(path, encoding="utf-8").read()
        except OSError as err:
            raise GhError(f"could not read {path}: {err.strerror}") from None
    return value


def key_values(raw: list[str] | None, typed_values: list[str] | None) -> dict[str, Any]:
    out: dict[str, Any] = {}
    for pairs, conv in ((raw, str), (typed_values, typed)):
        for pair in pairs or []:
            key, sep, value = pair.partition("=")
            if not sep:
                raise GhError(f"field {pair!r} needs the form key=value", 2)
            out[key] = conv(value)
    return out


def cmd_workflow(gitea: Gitea, args: argparse.Namespace) -> int:
    file = gitea.workflow_file(args.workflow)
    inputs = {k: v if isinstance(v, str) else json.dumps(v) for k, v in key_values(args.raw_field,
                                                                                    args.field).items()}
    ref = args.ref or gitea.default_branch()
    gitea.call("POST", gitea.r(f"actions/workflows/{file}/dispatches"), body={"ref": ref, "inputs": inputs})
    print(f"Created workflow_dispatch event for {file} at {ref}", file=sys.stderr)
    return 0
