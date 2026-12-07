"""The usage pacer's step in the Delivery Lead round (#2289): read the week's usage, move the ladder, log one line.

The reading comes from the usage watch's state comment on the Office ops issue (scripts/usage_watch.py, hourly) and
the committed screenshot rows, picked by HQ's own rule (hq_data_usage.pool_reading), so the log and the USAGE tab
agree. Two Gitea calls through the round's budgeted `gitea`: the ops issue, then only its comments edited in the last
WATCH_WINDOW (the watch edits its comment every hour), so the read stays one short page however long the issue grows.

PR 2a adds the ladder (usage_pacer_ladder.py): its {"step", "changed_at"} lives in the round's state under
"usage_pacer", a guard that applies (usage_pacer_guards.py, one more GET) holds a step up and is named, and the step
goes to STEP_FILE in the office web folder for HQ's card. Step 1 acts through the usage watch's boost on the same
line; step 3 opens DILSHAN's runners to full and leaving it puts them back (usage_pacer_runners.py, PR 2b, a detached
gentle_runner so the round never waits); step 2 changes nothing, since PRIVATE isn't wired. Nothing here starts work
or writes to Gitea. The guards hold the ladder only: the boost (decided by the manager on GitHub, which can't read
this PC's files) doesn't follow them yet, and the line says so. The line holds numbers and fixed guard names only.
PR 3 keeps this round's on, gap, reading, target and time there too, for the starve guard's "behind" push.
"""
from __future__ import annotations

import json
import os
import sys
from datetime import datetime, timedelta, timezone
from pathlib import Path

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import hq_data_usage  # noqa: E402  (HQ's reading rules, so the log and the USAGE tab agree)
import office_bots  # noqa: E402  (who the office is on Gitea)
import usage_pacer  # noqa: E402  (the line to 98% and which readings count)
import usage_pacer_guards  # noqa: E402  (the guards that hold a step up)
import usage_pacer_ladder  # noqa: E402  (the step from the gap)
import usage_pacer_runners  # noqa: E402  (step 3: DILSHAN's runners to full and back)
import usage_watch  # noqa: E402  (the watch's marker and its state comment)

ROOT = Path(__file__).resolve().parents[2]  # the checkout: the screenshot rows and pacer.json
WATCH_WINDOW = timedelta(hours=3)
STEP_FILE = Path(r"C:\gitea\www\office\usage-pacer.json")  # next to hq-extra.json: hq_data.py puts it on the card


def watch_state(call, now: datetime) -> dict | None:
    """The usage watch's newest state, or None when there is no ops issue or no watch comment edited lately."""
    issues = call("GET", f"/issues?state=open&type=issues&labels={usage_watch.OPS_LABEL}&limit=1") or []
    # Gitea drops an unknown label filter and lists every open issue, so the label must really be on it
    ops = [i for i in issues if isinstance(i, dict)
           and usage_watch.OPS_LABEL in {lb.get("name") for lb in i.get("labels") or [] if isinstance(lb, dict)}]
    if not ops:
        return None
    since = (now - WATCH_WINDOW).astimezone(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
    comments = call("GET", f"/issues/{int(ops[0]['number'])}/comments?since={since}") or []
    # only the office's Gitea accounts count (this always runs on Gitea, so no env decides it): a marker comment from
    # anyone else is not the watch
    mine = [c for c in comments if isinstance(c, dict) and str(c.get("body") or "").startswith(usage_watch.MARKER)
            and (c.get("user") or {}).get("login") in office_bots.GITEA_BOTS]
    return usage_watch.state_of(mine[-1]["body"]) if mine else None


def check(call, log, now: datetime | None = None, root: Path = ROOT, state: dict | None = None,
          files: dict | None = None, step_file: Path | None = None, runners=None) -> dict:
    """One pacer check: the pacer's view (as HQ shows it) with the ladder's step, and its one log line written.
    `state` is the round's state (the ladder is kept in it); `files` swaps the guards' state files in tests, and
    `runners` the light/full helper (runner_mode_async)."""
    now = now or datetime.now(timezone.utc)
    watch = watch_state(call, now)
    candidates = hq_data_usage.screenshot_readings(root) + (hq_data_usage.watch_candidates(watch) if watch else [])
    reading = hq_data_usage.pool_reading([c for c in candidates if c["pool"] == "all"], now)
    view = usage_pacer.view(now, reading, hq_data_usage.pacer_anchor(root, now))
    if watch is None and not view["on"]:
        view["note"] += f" (no usage watch update in the last {int(WATCH_WINDOW.total_seconds() // 3600)} h)"
    guards = usage_pacer_guards.blocking(call, files, now.timestamp()) if view["on"] else []
    state = {} if state is None else state
    old = state.get("usage_pacer")
    new, held = usage_pacer_ladder.next_step(old, view["drift"], view["on"], now, guards)
    view.update(step=new["step"], held_by=held or None)
    log(usage_pacer.log_line(view))
    state["usage_pacer"] = usage_pacer_runners.follow(old, new, now, log, runners or usage_pacer_runners.MODE, guards)
    # this round's numbers for the starve guard's "behind" push later in the round (starve_behind.py, PR 3)
    state["usage_pacer"].update(on=view["on"], gap=view["gap"], reading=view["reading_pct"],
                                target=view["target_pct"], at=now.timestamp())
    try:
        save(step_file or STEP_FILE, view, now)
    except OSError as err:  # the step is taken and logged; HQ shows "step ?" once the file is 30 minutes old
        log(f"usage pacer: step file not written: {type(err).__name__}")
    return view


def save(path: Path, view: dict, now: datetime) -> None:
    """The step for HQ's card, only where the office web folder exists (DILSHAN). A step and a guard name only.
    A path that isn't absolute (STEP_FILE read off Windows) is skipped, never written to the current folder."""
    if not path.is_absolute() or not path.parent.is_dir():
        return
    tmp = path.with_name(path.name + ".tmp")
    tmp.write_text(json.dumps({"v": 1, "step": view["step"], "held_by": view["held_by"],
                               "at": now.astimezone(timezone.utc).isoformat(timespec="seconds")}), encoding="utf-8")
    os.replace(tmp, path)
