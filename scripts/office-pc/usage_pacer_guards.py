"""The guards that hold the usage pacer's step up (#2289, PR 2a): the pacer never speeds up over one of them.

Read only, from what the guards already leave: the burn guard's or anyone's `office-paused` ticket on Gitea (one GET
through the round's budgeted `gitea`), disk_watch_state.json, battery_guard_state.json and PRIVATE's pause report
(private_report.py: "in use" or "low memory"). A file that is missing or broken holds nothing, so a guard that never
ran doesn't freeze the pacer. Only fixed guard names come out: no ticket text, no numbers from the files.
"""
from __future__ import annotations

import json
import pathlib
import sys
import time

HERE = pathlib.Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import private_report  # noqa: E402 - sits next to this file (#1665)

PAUSED_LABEL = "office-paused"
BURN_TITLE = "(burn guard)"  # burn_guard.py's ticket title ends with this
FILES = {"disk": HERE / "disk_watch_state.json", "battery": HERE / "battery_guard_state.json",
         "private": private_report.REPORT}
PRIVATE_REASONS = {"in use": "PRIVATE in use", "low memory": "memory"}  # private_pause.py's pause reasons


def _json(path: pathlib.Path) -> dict:
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}
    return data if isinstance(data, dict) else {}


def paused(call) -> list[str]:
    """"burn guard" or "office-paused" when an open ticket really carries the label (Gitea may drop the filter)."""
    issues = call("GET", f"/issues?state=open&type=issues&labels={PAUSED_LABEL}&limit=5") or []
    held = [i for i in issues if isinstance(i, dict)
            and PAUSED_LABEL in {lb.get("name") for lb in i.get("labels") or [] if isinstance(lb, dict)}]
    if not held:
        return []
    return ["burn guard" if any(str(i.get("title") or "").endswith(BURN_TITLE) for i in held) else PAUSED_LABEL]


def local(files: dict | None = None, now: float | None = None) -> list[str]:
    """The guards on this PC and PRIVATE that apply now, from their own state files."""
    files = {**FILES, **(files or {})}
    now = time.time() if now is None else now
    out = []
    if _json(files["disk"]).get("low") is True:
        out.append("disk watch")
    battery = _json(files["battery"])
    last = battery.get("last")
    if battery.get("paused_by") == "battery" or (isinstance(last, dict) and last.get("ac") is False):
        out.append("battery guard")
    private = private_report.load(files["private"]).get("PRIVATE")
    if isinstance(private, dict) and private.get("state") in private_report.PLANNED \
            and private_report.fresh(private, now) and private.get("reason") in PRIVATE_REASONS:
        out.append(PRIVATE_REASONS[private["reason"]])
    return out


def blocking(call, files: dict | None = None, now: float | None = None) -> list[str]:
    """Every guard that holds a step up now, the Gitea one first."""
    return paused(call) + local(files, now)
