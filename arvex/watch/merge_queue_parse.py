"""Reading Gitea's answers and the saved state for the merge queue (#1476), split out of `merge_queue` (#1709)."""

from __future__ import annotations

from dataclasses import replace
from datetime import datetime

from .merge_queue_types import (
    _SHA,
    GATE_CONTEXT,
    IDLE,
    CiState,
    ForgeDown,
    GateState,
    QueuedPr,
    QueueState,
    Skip,
)

# -- reading Gitea's answers (pure, so the CLI's adapter stays thin)

def _when(value: object) -> datetime | None:
    if not isinstance(value, str) or not value:
        return None
    try:
        when = datetime.fromisoformat(value.replace("Z", "+00:00"))
    except ValueError:
        return None
    return when if when.tzinfo is not None else None


def parse_pr(item: object) -> QueuedPr | None:
    """One open PR from /pulls, or None when it isn't one the queue may touch: a fork's branch (the queue's clone
    can only push to this repo) or an answer of an odd shape."""
    if not isinstance(item, dict):
        return None
    head, base = item.get("head"), item.get("base")
    if not isinstance(head, dict) or not isinstance(base, dict):
        return None
    number, sha, branch, created = item.get("number"), head.get("sha"), head.get("ref"), _when(item.get("created_at"))
    head_repo, base_repo = head.get("repo_id"), base.get("repo_id")
    if (not isinstance(number, int) or isinstance(number, bool) or number <= 0 or not isinstance(sha, str)
            or not _SHA.fullmatch(sha) or not isinstance(branch, str) or not isinstance(base.get("ref"), str)
            or created is None or not isinstance(head_repo, int) or head_repo != base_repo):
        return None
    labels = frozenset(lab["name"] for lab in item.get("labels") or []
                       if isinstance(lab, dict) and isinstance(lab.get("name"), str))
    return QueuedPr(number, sha, branch, base["ref"], labels, created, item.get("draft") is True)


def parse_ci(answer: object) -> CiState:
    """The newest ci.yml run on a commit that wasn't cancelled or skipped decides, so a green re-run beats a red one."""
    runs = answer.get("workflow_runs") if isinstance(answer, dict) else None
    if not isinstance(runs, list):
        raise ForgeDown("the CI runs came back in an odd shape")
    live = [r for r in runs if isinstance(r, dict) and isinstance(r.get("id"), int)
            and r.get("conclusion") not in ("cancelled", "skipped")]
    if not live:
        return "none"
    newest = max(live, key=lambda r: r["id"])
    if newest.get("status") == "completed":
        return "green" if newest.get("conclusion") == "success" else "red"
    return "running" if newest.get("status") in ("running", "in_progress") else "queued"


def parse_gate(answer: object) -> GateState:
    """The newest "Approval gate" status on a commit, from Gitea's combined status."""
    statuses = answer.get("statuses") if isinstance(answer, dict) else None
    if not isinstance(statuses, list):
        raise ForgeDown("the commit statuses came back in an odd shape")
    gates = [s for s in statuses if isinstance(s, dict) and s.get("context") == GATE_CONTEXT]
    if not gates:
        return "none"
    newest = max(gates, key=lambda s: s.get("id") if isinstance(s.get("id"), int) else 0)
    state = newest.get("status") or newest.get("state")
    return state if state in ("pending", "success", "failure") else "failure" if state == "error" else "pending"


def state_to_json(state: QueueState) -> dict:
    return {"v": 1, "phase": state.phase, "pr": state.pr, "head": state.head, "main": state.main,
            "since": state.since.isoformat() if state.since else None, "nudged": state.nudged,
            "fixer_owed": state.fixer_owed,
            "skipped": {str(n): {"head": s.head, "retry": s.retry} for n, s in state.skipped.items()}}


def _skip_from_json(value: object) -> Skip | None:
    head, retry = (value.get("head"), value.get("retry", "")) if isinstance(value, dict) else (None, None)
    if not isinstance(head, str) or not _SHA.fullmatch(head) or retry not in ("", "ci", "gate"):
        return None
    return Skip(head, retry)


def state_from_json(data: object) -> QueueState:
    """The saved state, or IDLE when anything in it is off: idle only means the next PR is picked and caught up
    again, which is safe."""
    if not isinstance(data, dict) or data.get("v") != 1:
        return IDLE
    skipped = data.get("skipped")
    kept = ({int(n): s for n, value in skipped.items() if isinstance(n, str) and n.isdigit()
             and (s := _skip_from_json(value)) is not None} if isinstance(skipped, dict) else {})
    owed = data.get("fixer_owed") is True
    phase, pr, head, main = data.get("phase"), data.get("pr"), data.get("head"), data.get("main")
    since = _when(data.get("since"))
    if (phase not in ("waiting_ci", "waiting_gate") or not isinstance(pr, int) or isinstance(pr, bool) or pr <= 0
            or not isinstance(head, str) or not _SHA.fullmatch(head) or not isinstance(main, str)
            or not _SHA.fullmatch(main) or not isinstance(data.get("nudged"), bool) or since is None):
        return replace(IDLE, skipped=kept, fixer_owed=owed)  # idle, or in flight with something off
    return QueueState(phase, pr, head, main, since, data["nudged"], kept, owed)
