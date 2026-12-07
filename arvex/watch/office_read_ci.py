"""The CI, release and compare parsers the office self-check uses (#1246, #1634)."""

from __future__ import annotations

import re
from datetime import datetime
from typing import Any

from .office_read_base import APPROVED_LABEL, _dicts, _labels, _number, _time
from .self_checks import WORKFLOW_FILE

HELPER_SKIPS = frozenset({"changes-requested", "merge-conflict"})  # labels office-automerge.yml refuses
MERGE_BASE = "main"  # the helper merges into this; a PR stacked on another branch waits for that branch
CLASH_LABEL = "merge-conflict"
_TAG = re.compile(r"[A-Za-z0-9._-]+")
_SHA = re.compile(r"[0-9a-f]{7,64}")


def parse_workflows(answer: Any) -> dict[str, str] | None:
    """Workflow file name -> Gitea's state. Anything but "active" is off."""
    found = _dicts(answer, "workflows")
    if found is None:
        return None
    return {w["id"]: w["state"] for w in found if isinstance(w.get("id"), str) and isinstance(w.get("state"), str)
            and WORKFLOW_FILE.fullmatch(w["id"])}


def parse_has_ci(answer: Any) -> bool | None:
    """True when the commit has a CI run that wasn't cancelled (queued and running count: CI is on its way). Runs, not
    commit statuses: Gitea writes no status for a workflow_dispatch run, so CI office-ci.yml started would look like
    none (#1246)."""
    runs = _dicts(answer, "workflow_runs")
    return None if runs is None else any(r.get("conclusion") not in ("cancelled", "skipped") for r in runs)


def parse_green_at(answer: Any) -> datetime | None:
    """When the commit's newest CI run finished green, or None if it hasn't: queued, running, red or cancelled. The
    newest run decides, so a green re-run counts over an older red one. A skipped run is no result. `completed_at` is
    only read on a finished run: Gitea says 1970 on the others. This is a simpler read than the merge helper's, which
    looks at commit statuses first and at dispatched runs only when there are none."""
    runs = [r for r in _dicts(answer, "workflow_runs") or [] if r.get("conclusion") != "skipped"]
    newest = max(runs, key=lambda r: r["id"] if _number(r.get("id")) else 0, default=None)
    return _time(newest.get("completed_at")) if newest is not None and newest.get("conclusion") == "success" else None


def parse_newest_run(answer: Any) -> datetime | None:
    """When the workflow's newest run that wasn't cancelled started: a timer that only queues and gets cancelled
    isn't working. `skipped` counts, because that is a timer firing while the office is paused or in quiet hours."""
    runs = _dicts(answer, "workflow_runs") or []
    return max((t for r in runs if r.get("conclusion") != "cancelled" and (t := _time(r.get("created_at")))),
               default=None)


def parse_release(answer: Any) -> tuple[str, datetime] | None:
    """The newest published release's tag and time, or None."""
    for release in _dicts(answer) or []:
        tag, when = release.get("tag_name"), _time(release.get("published_at"))
        if (not release.get("draft") and not release.get("prerelease") and isinstance(tag, str)
                and _TAG.fullmatch(tag) and when is not None):
            return tag, when
    return None


def parse_compare_paths(answer: Any) -> list[str] | None:
    """The paths changed in a compare: Gitea lists them under each commit."""
    commits = _dicts(answer, "commits")
    if commits is None:
        return None
    return [f["filename"] for c in commits for f in _dicts(c, "files") or [] if isinstance(f.get("filename"), str)]


def _merge_ready_at(pr: dict, runs: Any) -> datetime | None:
    """When this PR became ready for the merge helper: the later of its last update (Gitea has no time for the label
    alone) and CI finishing green. None unless it is approved, based on main and green. A draft, or one labelled
    changes-requested or merge-conflict, is left out too (office-automerge.yml skips the same). One that clashes with
    main is left out: the helper catches it up or hands it back, and that isn't waiting on the helper's loop."""
    base = pr.get("base")
    labels = _labels(pr)
    if APPROVED_LABEL not in labels or not isinstance(base, dict) or base.get("ref") != MERGE_BASE:
        return None
    if labels & HELPER_SKIPS or pr.get("draft") is True or pr.get("mergeable") is False:
        return None
    green, updated = parse_green_at(runs), _time(pr.get("updated_at"))
    return max(green, updated) if green and updated else None


def parse_labelled_at(timeline: Any, label: str) -> datetime | None:
    """When `label` last went on, from an issue's timeline (Gitea: a "label" entry with body "1" is an add)."""
    entries = _dicts(timeline) or []
    return max((t for e in entries if e.get("type") == "label" and e.get("body") == "1"
                and isinstance(e.get("label"), dict) and e["label"].get("name") == label
                and (t := _time(e.get("created_at"))) is not None), default=None)


def parse_copy_compare(answer: Any) -> tuple[int, datetime | None] | None:
    """(commits the copy lacks, time of the oldest of them) from a compare of the copy's HEAD with main, or None.
    The count is Gitea's `total_commits`, else the length of `commits`; the time is the earliest commit date."""
    if not isinstance(answer, dict):
        return None
    commits = _dicts(answer, "commits")
    total = answer.get("total_commits")
    if isinstance(total, int) and not isinstance(total, bool) and total >= 0:
        count = total
    elif commits is not None:
        count = len(commits)
    else:
        return None
    dates = []
    for c in commits or []:
        info = c.get("commit")
        committer = info.get("committer") if isinstance(info, dict) else None
        when = _time(committer.get("date")) if isinstance(committer, dict) else None
        if when is not None:
            dates.append(when)
    return count, min(dates) if dates else None
