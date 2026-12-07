"""Claude app guard (#1514, #1508): the Claude desktop app on this laptop stays up, so office threads can be woken.

Plain script, no Claude, run by the Delivery Lead every 10 minutes.

What the app's own log showed on 11 Nov: a thread's session isn't crashing when it "drops". The app stops a session
that has been idle and starts it again within a second or two when a message arrives. So a session never needs a
restart from outside. What does need watching is the app itself: with the app closed, no message can wake a thread.

Each run:
- App not running: start it (at most 3 times an hour) and send one push. Still down 15 minutes later: a second push.
- App running but its Remote Control log has been silent for 75 minutes (it writes a summary every hour): one push.
  The app is left alone, because closing it would end every session that is working.
- Back to normal: one "back" push.
- Last run more than 25 minutes ago (the laptop slept or was off, or the guard wasn't running), no last run saved, or
  the app just came back after a close: the 75 minutes start from this run, not from the old log line, so a healthy
  app isn't called stuck before it writes its hourly summary (#1539). Once "looks stuck" has gone out only a new log
  line clears it, so a sleep never gives a false "back".
After the "won't stay open" push the guard keeps starting the app (at most 3 times an hour, once that hour has
passed) with no further pushes, until the app is back.

A closed app is reopened even when Dilshan closed it himself, because the office can't tell the difference. To keep
it closed on purpose, make an empty file `C:\\gitea\\office-tools\\claude-app-off`; delete it to switch the guard on
again. With Remote Control switched off on purpose the log stays silent: that gives one push, then quiet.
"""
from __future__ import annotations

import os
import pathlib
import subprocess
import time
from datetime import datetime

APP_ID = r"shell:AppsFolder\Claude_pzs8sxrjxfjjc!Claude"
RC_LOG = pathlib.Path(os.environ.get("LOCALAPPDATA", "")) / "Claude" / "logs" / "remote-control.log"
OFF_FILE = pathlib.Path(r"C:\gitea\office-tools\claude-app-off")  # while this file exists the guard does nothing
QUIET = 75 * 60
STILL_DOWN = 15 * 60
GAP = 25 * 60  # the guard runs every 10 minutes; a longer gap means sleep, a reboot or the guard switched off (25,
# not 20, so one late or skipped round doesn't restart the 75 minutes)
MAX_STARTS_AN_HOUR = 3
_COUNT = ("(Get-Process claude -ErrorAction SilentlyContinue | "
          "Where-Object { $_.Path -like '*WindowsApps\\Claude_*' } | Measure-Object).Count")


def app_running() -> bool:
    """Raises when PowerShell fails or prints no count, so a failed check is never read as "closed"."""
    r = subprocess.run(["powershell", "-NoProfile", "-Command", _COUNT], capture_output=True, text=True, timeout=60)
    if r.returncode != 0:
        raise RuntimeError(f"powershell process check failed with exit code {r.returncode}")
    return int(r.stdout.strip()) > 0


def start_app() -> None:
    subprocess.Popen(["explorer.exe", APP_ID])


def log_age(path: pathlib.Path, now: float) -> float | None:
    """Seconds since the last dated line in the app's Remote Control log. None when it can't be read."""
    try:
        with path.open("rb") as f:
            f.seek(0, 2)
            f.seek(max(0, f.tell() - 8192))
            tail = f.read().decode("utf-8", "replace").splitlines()
    except OSError:
        return None
    for line in reversed(tail):
        try:  # the app logs local time, so a naive (local) datetime is right here, not UTC
            return now - datetime.strptime(line[:19], "%Y-%m-%d %H:%M:%S").timestamp()
        except ValueError:
            continue
    return None


def check(push, log, state: dict, now: float | None = None, running=app_running, start=start_app,
          rc_log: pathlib.Path = RC_LOG, off_file: pathlib.Path = OFF_FILE) -> str:
    """Returns what it found: "ok", "started", "down", "gave-up", "quiet" or "off"."""
    now = time.time() if now is None else now
    if off_file.exists():  # Dilshan closed the app on purpose: leave it closed and stay quiet
        state.pop("claude_app", None)
        return "off"
    st = state.setdefault("claude_app", {})
    if st.get("last_run") is None or now - st["last_run"] > GAP:  # an old log line says nothing after a gap
        st["quiet_from"] = now
    st["last_run"] = now
    if not running():
        st.setdefault("down_since", now)
        starts = [t for t in st.get("starts", []) if now - t < 3600]
        if len(starts) >= MAX_STARTS_AN_HOUR:
            st["starts"] = starts
            if not st.get("told_gave_up"):
                st["told_gave_up"] = True
                push("ARVEX: Claude app is down", "The Claude app on this laptop won't stay open after 3 starts in an "
                     "hour. Office threads here can't be woken until it is opened by hand.")
                log("CLAUDE APP GUARD gave up after 3 starts in an hour")
            return "gave-up"
        start()
        st["starts"] = starts + [now]
        if not st.get("told_down"):
            st["told_down"] = True
            push("ARVEX: Claude app restarted", "The Claude app on this laptop was closed, so office threads could not "
                 "be woken. I started it again. To keep it closed, create C:\\gitea\\office-tools\\claude-app-off.")
            log("CLAUDE APP GUARD app was not running: started it")
            return "started"
        if now - st["down_since"] >= STILL_DOWN and not st.get("told_still_down"):
            st["told_still_down"] = True
            push("ARVEX: Claude app is still down", "The Claude app on this laptop has been closed for 15 minutes and "
                 "starting it hasn't worked yet. Still trying.")
            log("CLAUDE APP GUARD still down after 15 minutes")
        return "down"
    was_down = any(st.get(k) for k in ("told_down", "told_still_down", "told_gave_up"))
    if was_down:  # its last log line is from before it closed
        st["quiet_from"] = now
    age = log_age(rc_log, now)
    if age is not None and st.get("quiet_from") is not None and not st.get("told_quiet"):  # stuck stays stuck
        age = min(age, now - st["quiet_from"])
    if age is not None and age > QUIET:
        if not st.get("told_quiet"):
            st["told_quiet"] = True
            push("ARVEX: Claude app looks stuck", f"The Claude app is open but its Remote Control log has been silent "
                 f"for {int(age // 60)} minutes. Office threads on this laptop may not wake. It may need a restart.")
            log(f"CLAUDE APP GUARD remote control log silent for {int(age // 60)} minutes")
        return "quiet"
    if was_down or st.get("told_quiet"):
        push("ARVEX: Claude app is back", "The Claude app on this laptop is open and answering again.")
        log("CLAUDE APP GUARD back to normal")
    state["claude_app"] = {"starts": [t for t in st.get("starts", []) if now - t < 3600],
                           **{k: st[k] for k in ("last_run", "quiet_from") if k in st}}
    return "ok"
