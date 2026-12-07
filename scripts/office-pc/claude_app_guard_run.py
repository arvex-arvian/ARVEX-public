"""Run the Claude app guard (#1514) on a laptop that has no Delivery Lead, such as PRIVATE.

Scheduled task, every 10 minutes, as the logged-on user (it has to open a window):
    pythonw claude_app_guard_run.py --env C:\\Users\\User\\ARVEX\\.env

First run `python claude_app_guard_run.py --check` by hand. It only prints what the guard sees and changes nothing.
If it says the app is not running while the app is open, the Claude app on that laptop is not the Store install:
don't create the task, or it would try to open the app every 10 minutes.

Needs `claude_app_guard.py`, `heartbeat.py` and `state_file.py` in the same folder. State, log and the off file sit
next to this file: an empty `claude-app-off` there keeps the app closed on purpose.
"""
from __future__ import annotations

import argparse
import http.client
import pathlib
import time

import claude_app_guard
import heartbeat
import state_file

HERE = pathlib.Path(__file__).parent


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--env")
    ap.add_argument("--check", action="store_true")
    a = ap.parse_args()
    if a.check:
        age = claude_app_guard.log_age(claude_app_guard.RC_LOG, time.time())
        print("app running:", claude_app_guard.app_running())
        print("remote control log:", "not found" if age is None else f"last line {int(age // 60)} minutes ago")
        return
    ntfy_topic = heartbeat.topic(a.env)
    state_path = HERE / "claude_app_guard_state.json"

    def log(msg: str) -> None:
        with (HERE / "claude_app_guard.log").open("a", encoding="utf-8") as f:
            f.write(f"{time.strftime('%d %b %H:%M')} {msg}\n")

    def push(title: str, msg: str) -> None:
        try:
            heartbeat.send(ntfy_topic, title, msg)
        except (OSError, http.client.HTTPException) as err:
            log(f"push failed: {type(err).__name__}")

    state = state_file.load(state_path, log, push)  # #1647: a broken file must not stop the guard
    claude_app_guard.check(push, log, state, off_file=HERE / "claude-app-off")
    state_file.save(state_path, state, log)


if __name__ == "__main__":
    main()
