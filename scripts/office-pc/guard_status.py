"""Guard status page (#1515): Dilshan can watch the office guards working, from his phone.

The Delivery Lead calls `write()` as the last step of each round. It writes two files into the office web folder,
which is already served on the tailnet:
- `guards.json`: one row per guard (name, ok / alert / skipped / info, a plain line, when it last ran);
- `guards-history.json`: one short entry per round for the last 7 days, for the history strips;
- `guards.html`: a small page that reads those files every minute. It turns red on its own when the file is over
  25 minutes old, because then the Delivery Lead has stopped and nothing on the page can be trusted. Each guard has
  a strip of small blocks for the last 24 hours or 7 days: green ok, red needs a look, amber did not run, and dark
  for a stretch with no round at all (the Delivery Lead or the laptop was down).

No secrets and no ticket text beyond numbers and counts go into these files.

Most rows sit in guard_rows.py, and the page and its file writing in guard_page.py, next to this file (#1778).
"""
from __future__ import annotations

import pathlib
import sys
import time

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent))  # loaded by file path, not as a package

try:  # it writes the drain marks (#1703); not copied to office-tools means no drain runs
    import gentle_runner  # noqa: E402
except ImportError:
    gentle_runner = None
try:  # #1934: the clashes-per-day row; not copied to office-tools means no row, not a stale page
    import clash_days  # noqa: E402
except ImportError:
    clash_days = None
import guard_page  # noqa: E402 - sits next to this file (#1778)
from guard_page import PAGE  # noqa: E402,F401 - re-exported
from guard_rows import (  # noqa: E402,F401 - re-exported
    CUT_OFF_ALERT,
    PLANNED_PAUSE_LATE,
    cut_off_row,
    disk_row,
    docker_row,
    milestone_row,
    power_row,
    private_row,
    red_numbers,
    speed_row,
)
from module_view import ModuleView  # noqa: E402

OUT_DIR = pathlib.Path(r"C:\gitea\www\office")
KEEP = 7 * 86400
TICKET_URL = "https://dilshan.example-tailnet.ts.net:8443/arvex/ARVEX/issues/"
SKIP_WORDS = {  # row name -> words the Delivery Lead logs when that guard could not run this round
    "Claude app guard (DILSHAN)": "claude app guard skipped",
    "Still-stuck digest": "digest skipped",
    "Runner guard": "runner guard skipped",
    "Promise guard": "promise guard skipped",
    "Usage burn guard": "burn guard skipped",
    "Heartbeat": "heartbeat skipped",
    "Red tickets": "red tickets skipped",
    "Docker guard": "docker guard skipped",
    "Speed": "speed guard skipped",
    "Milestones": "milestone guard skipped",
    "Disk space (C:)": "disk guard skipped",
    "Power (DILSHAN)": "battery guard skipped",
    "PR clashes": "clash count skipped",
}
DOCKER_STATE = pathlib.Path(r"C:\gitea\office-tools\docker_guard_state.json")  # written by docker_guard.py (#1533)
SPEED_STATE = pathlib.Path(r"C:\gitea\office-tools\speed_guard_state.json")  # written by speed_guard.py (#1571)
MODE_STATE = pathlib.Path(r"C:\gitea\office-tools\light_mode_state.json")  # written by gentle_runner.py (#1617)
MILESTONE_STATE = pathlib.Path(r"C:\gitea\office-tools\milestone_guard_state.json")  # milestone_guard.py (#1594)
DISK_STATE = pathlib.Path(r"C:\Users\dilsh\ARVEX\data\disk_guard.json")  # written by scripts/disk_guard.py (#1529)
BATTERY_STATE = pathlib.Path(r"C:\gitea\office-tools\battery_guard_state.json")  # written by battery_guard.py (#1655)
LIVE = ModuleView(globals())  # #1778: guard_page.write reads this file's globals through it


def mode_row(mode: dict | None, now: float | None = None) -> dict:
    """Light or full mode and each runner's capacity (#1617), from gentle_runner.py's state file."""
    if not isinstance(mode, dict) or mode.get("mode") not in ("light", "full"):
        return {"name": "Runner mode", "state": "ok",
                "detail": "No mode set yet: the runners use their own settings."}
    caps = mode.get("capacity") or {}
    text = ", ".join(f"{n} {c}" for n, c in sorted(caps.items())) or "no runners"
    pending = sorted(mode.get("pending") or [])
    detail = f"{mode['mode'].capitalize()} mode. Jobs at once: {text}."
    draining = sorted(gentle_runner.live_drains(mode, time.time() if now is None else now)) if gentle_runner else []
    if draining:  # the runner guard counts these as paused (#1703)
        detail += f" Paused while it finishes its jobs before a restart: {', '.join(draining)}."
    if pending:
        return {"name": "Runner mode", "state": "alert",
                "detail": detail + f" {', '.join(pending)} still had jobs running at the 2 hour limit and was not "
                          "restarted. The new capacity starts when it restarts."}
    return {"name": "Runner mode", "state": "ok", "detail": detail}


def rows(state: dict, round_lines: list[str], now: float, docker: dict | None = None, disk: dict | None = None,
         free: float | None = None, speed: dict | None = None, battery: dict | None = None,
         milestones: dict | None = None, mode: dict | None = None, running: list[str] | None = (),
         disabled: list[str] | None = (), private: dict | None = None) -> list[dict]:
    when = time.strftime("%I:%M%p", time.localtime(now)).lstrip("0").lower()
    out = [{"name": "Delivery Lead round", "state": "ok",
            "detail": f"Finished a round in {state.get('round_seconds', '?')} seconds. It runs every 10 minutes."}]
    app = state.get("claude_app") or {}
    if app.get("told_gave_up"):
        out.append({"name": "Claude app guard (DILSHAN)", "state": "alert",
                    "detail": "The Claude app won't stay open after 3 starts. It needs opening by hand."})
    elif app.get("told_down"):
        out.append({"name": "Claude app guard (DILSHAN)", "state": "alert",
                    "detail": "The Claude app was closed. Starting it again."})
    elif app.get("told_quiet"):
        out.append({"name": "Claude app guard (DILSHAN)", "state": "alert",
                    "detail": "The Claude app is open but its Remote Control log is silent."})
    else:
        out.append({"name": "Claude app guard (DILSHAN)", "state": "ok", "detail": "The Claude app is open and answering."})
    out.append({"name": "Heartbeat", "state": "ok",
                "detail": "Written every round. The PRIVATE laptop reads it and pushes you if it stops for 30 minutes."})
    digest = state.get("digest") or {}
    found = digest.get("found")
    if found is None:  # the digest has not run yet: show what it last told
        stuck = sorted(k for k in (digest.get("told_state") or {}).get("keys") or [] if k != "empty")  # #2139
    else:
        stuck = [found[k] for k in sorted(found) if k != "empty"]  # #1763: an empty queue waits for Dilshan
    out.append({"name": "Still-stuck digest", "state": "alert" if stuck else "ok",
                "detail": f"{len(stuck)} thing(s) stuck right now: " + " ".join(stuck)
                if stuck else "Nothing is stuck." + (" The queue is empty: it waits for you to pick work."
                                                       if "empty" in (found or {}) else "")})
    found = found or {}
    now_wrong = state.get("runner_now") or []
    out.append({"name": "Runner guard", "state": "alert" if now_wrong else "ok",
                "detail": f"{len(now_wrong)} runner problem(s) right now." if now_wrong
                else "Runners are checking in and jobs are passing."})
    # Red for 2 hours after a miss (it was pushed then). After that it is history: say so, but in green, because
    # a row that stays red for a day after one miss hides the next one.
    told = state.get("promises_told") or {}
    fresh = sorted(k.split(":")[0] for k, t in told.items() if now - t < 2 * 3600)
    today = sorted({k.split(":")[0] for k, t in told.items() if now - t < 86400})
    if fresh:
        detail = f"A promised time was missed in the last 2 hours (ticket {', '.join(fresh)})."
    elif today:
        detail = f"Nothing missed in the last 2 hours. Earlier today: 1 or more on ticket {', '.join(today)}."
    else:
        detail = "No promised time was missed in the last day."
    out.append({"name": "Promise guard", "state": "alert" if fresh else "ok", "detail": detail})
    paused = found.get("paused")
    out.append({"name": "Usage burn guard", "state": "alert" if paused else "ok",
                "detail": paused or "Checked: usage is not burning with nothing merging."})
    out.append({"name": "Red tickets", "state": "ok",
                "detail": f"{len(red_numbers(state))} ticket(s) open for what is red. Each red gets one."})
    out.append(docker_row(docker or {}, now, running, disabled))
    out.append(speed_row(speed))
    out.append(milestone_row(milestones, time.strftime("%Y-%m-%d", time.localtime(now))))
    out.append(disk_row(disk, free))
    out.append(power_row(battery))
    out.append(mode_row(mode, now))
    out.append(private_row(private or {}, now))  # #1665: PRIVATE's own pause, from its beat
    out.append(cut_off_row(digest.get("cut_off")))
    out += [clash_days.row(state, now)] if clash_days else []
    joined = "\n".join(round_lines).lower()
    for row in out:
        row["last_run"] = when
        words = SKIP_WORDS.get(row["name"])
        if words and words in joined:
            row["state"], row["detail"] = "skipped", "Could not run this round (see the Delivery Lead log)."
    out.append({"name": "Guards on the PRIVATE laptop", "state": "info", "last_run": "",
                "detail": "Heartbeat watch and Claude app guard run there every 10 minutes. They report by push, not on this page."})
    return out


def remember(history: list[dict], new_rows: list[dict], now: float) -> list[dict]:
    """One short entry per round, 7 days kept: the time and each guard's state as one letter (o, a or s)."""
    entry = {"t": int(now), "s": {r["name"]: r["state"][0] for r in new_rows if r["state"] != "info"}}
    return [h for h in history if now - h.get("t", 0) < KEEP] + [entry]


def write(state: dict, log_path: pathlib.Path, offset: int, out_dir: pathlib.Path = OUT_DIR,
          now: float | None = None, docker_state: pathlib.Path = DOCKER_STATE,
          disk_state: pathlib.Path | None = None, free: float | None = None,
          speed_state: pathlib.Path | None = None, battery_state: pathlib.Path | None = None,
          milestone_state: pathlib.Path | None = None, mode_state: pathlib.Path | None = None,
          find_running=None, find_disabled=None) -> None:
    return guard_page.write(LIVE, state, log_path, offset, out_dir, now, docker_state, disk_state, free, speed_state,
                            battery_state, milestone_state, mode_state, find_running or guard_page.find_running,
                            find_disabled or guard_page.find_disabled)
