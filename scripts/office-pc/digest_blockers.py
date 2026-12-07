"""Why each approved PR on the digest's `approved` line hasn't merged yet (#2322).

#1555 explained a waiting approved PR on the health page only. The digest still said just "3 approved PR(s) have
waited over an hour", so 2302, 2308 and 2309 went red on 1 Dec with no reason, and a PR the merging side had set aside
at its head sat on `ready-to-merge` with nothing saying so. Each waiting PR now carries its blocker, read from what the
office already knows: the PR itself (a conflict, not based on main), the merge queue's skip list (data/merge_queue.json,
with the reason from data/merge_queue.log) and the Delivery Lead's state (the PR in the merge helper, one released
from it, one with a red Approval gate). Nothing here calls Gitea, and a missing or broken queue file is no blocker.
"""
from __future__ import annotations

import json
import pathlib
import re
from collections.abc import Callable

QUEUE_DATA = pathlib.Path(r"C:\Users\dilsh\ARVEX\data")  # where scripts/merge_queue.py keeps its state and log
LOG_TAIL = 64 * 1024  # bytes of the queue's log read for skip reasons: hours of ticks, never the whole file
WHY_MAX = 80
# One tick's line is its moves joined by "; " (scripts/merge_queue.py); a skip reads "pr=N skipped: <why>".
SKIP = re.compile(r"\bpr=(\d+) skipped: (.+?)(?=; |$)")
RETRY_WHY = {"ci": "CI not green on this commit", "gate": "Approval gate not green on this commit",
             "": "set aside at this commit; a new push brings it back"}


def _reasons(log: pathlib.Path) -> dict[int, str]:
    """The newest skip reason for each PR in the last LOG_TAIL bytes of the queue's log."""
    try:
        with log.open("rb") as f:
            f.seek(max(0, f.seek(0, 2) - LOG_TAIL))
            text = f.read().decode("utf-8", "replace")
    except OSError:
        return {}
    out = {}
    for line in text.splitlines():
        for m in SKIP.finditer(line):
            out[int(m.group(1))] = m.group(2).strip()
    return out


def read_queue_skips(folder: pathlib.Path | None = None) -> dict[int, dict]:
    """{PR: {"head", "retry", "why"}} for each PR the merge queue skipped, or {} when it can't be read."""
    folder = QUEUE_DATA if folder is None else folder
    try:
        data = json.loads((folder / "merge_queue.json").read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}
    skipped = data.get("skipped") if isinstance(data, dict) else None
    if not isinstance(skipped, dict):
        return {}
    out = {int(n): {"head": s["head"], "retry": str(s.get("retry") or ""), "why": ""} for n, s in skipped.items()
           if str(n).isdigit() and isinstance(s, dict) and isinstance(s.get("head"), str)}
    if out:
        reasons = _reasons(folder / "merge_queue.log")
        for n, s in out.items():
            s["why"] = reasons.get(n, "")
    return out


def blocker(p: dict, lead: dict, skips: dict[int, dict], now: float) -> str:
    """One PR's blocker: conflict, not based on main, skipped: <why>, in the merge helper, or in queue."""
    n, head = str(p["number"]), (p.get("head") or {}).get("sha") or ""
    labels = {lb["name"] for lb in p.get("labels") or []}
    if "merge-conflict" in labels or p.get("mergeable") is False:
        return "conflict with main"
    if ((p.get("base") or {}).get("ref") or "main") != "main":
        return "not based on main"
    s = skips.get(p["number"])
    if s and head and s["head"] == head:
        why = s["why"] or RETRY_WHY.get(s["retry"], RETRY_WHY[""])
        return f"skipped: {why[:WHY_MAX]}"
    if head and (lead.get("gate_red") or {}).get(n) == head:
        return "skipped: Approval gate red on this commit"
    if head and (lead.get("released") or {}).get(n) == head:
        return "skipped: stuck in the merge helper, another try within the hour"
    handed = (lead.get("handed") or {}).get(n)
    if isinstance(handed, (int, float)):
        return f"in the merge helper for {max(0, int((now - handed) // 60))} min"
    return "in queue"


def why(lead: dict, now: float, read: Callable[[], dict[int, dict]] = read_queue_skips) -> Callable[[dict], str]:
    """A blocker reader for pr_problems. The queue's files are read once, and only if a PR has waited over an hour."""
    skips: list[dict[int, dict]] = []

    def one(p: dict) -> str:
        try:
            if not skips:
                skips.append(read())
            return blocker(p, lead, skips[0], now)
        except Exception:  # noqa: BLE001 - an odd state or PR shape must not cost the digest its red
            return "blocker not readable"

    return one
