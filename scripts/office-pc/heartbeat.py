"""Heartbeat (#1516): a dead guard is noticed, because quiet looks the same as healthy.

Every guard runs inside the Delivery Lead on one laptop. When that task or the laptop stops, every alarm stops with
it, and nobody is told (#1472 lasted 2.5 days this way). So:

- The Delivery Lead calls `beat()` at the end of each run. It writes the time to a small file that the office web
  page already serves on the tailnet (`/office/heartbeat.json`).
- The OTHER laptop runs `python heartbeat.py watch --url <that file's address> --name DILSHAN` from a scheduled
  task every 10 minutes. No Claude. When the time in the file is over 30 minutes old, or the file can't be fetched
  on three runs in a row (about 20 minutes after the first miss), it sends one push. It repeats every 2 hours
  while it lasts (not between 11pm and 7am: the first push goes out at any hour, the repeats wait for morning), and
  says once when it is back. A push that fails
  is written to `heartbeat_watch_state.log` next to the state file and tried again on the next run.

The watcher needs the ntfy topic on its own laptop: `ARVEX_NTFY_TOPIC` in the environment, or `--env <path to .env>`.
The topic is never printed. Copy `state_file.py` next to `heartbeat.py` there too: it keeps the watch state (#1647),
and `office_push.py`: it sends the push, which opens the office thread when tapped (#2306).
"""
from __future__ import annotations

import argparse
import http.client
import json
import os
import pathlib
import re
import sys
import time
import urllib.request

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent))
import office_push  # noqa: E402 - sits next to this file, on the watching laptop too (#2306)
import state_file  # noqa: E402 - sits next to this file, on the watching laptop too

env_path: str | None = None  # --env, where ARVEX_OFFICE_THREAD_URL is read too when it isn't in the environment
BEAT_FILE = pathlib.Path(r"C:\gitea\www\office\heartbeat.json")
LATE = 30 * 60
REPEAT = 2 * 3600
MISSES = 3  # misses in a row before "can't be reached"
FETCH_TIMEOUT = 60


def beat(path: pathlib.Path = BEAT_FILE, now: float | None = None, state: dict | None = None,
         prs: list[dict] | None = None) -> None:
    """`state` and `prs` are the round's: the beat then carries the last merge too (#2353, heartbeat_merges.py)."""
    now = time.time() if now is None else now
    data = {"epoch": int(now), "at": time.strftime("%Y-%m-%d %H:%M", time.localtime(now))}
    try:
        import heartbeat_merges  # #2353: sits next to this file; without it the beat is the plain one, as before

        data.update(heartbeat_merges.facts(path, state, prs, now))
    except Exception:  # noqa: BLE001 - the beat itself must always be written
        pass
    tmp = path.with_suffix(".tmp")
    tmp.write_text(json.dumps(data), encoding="utf-8")
    tmp.replace(path)


def judge(text: str | None, state: dict, now: float, name: str) -> tuple[str | None, str | None]:
    """(title, message) of the push to send now, or (None, None). `text` is the fetched file, None when unreachable."""
    problem = None
    if text is None:
        state["misses"] = state.get("misses", 0) + 1
        if state["misses"] < MISSES:
            # A miss is "don't know yet", not healthy, so it must not say "back". On 13 Nov 3:15pm two slow replies
            # under full office load (HQ took 4-30 s) pushed "can't be reached" while DILSHAN was fine, so it takes
            # three misses in a row (the third about 20 minutes after the first), each allowed 60 s.
            return None, None
        problem = f"The {name} laptop's office page can't be reached. The laptop may be off, asleep or offline."
    else:
        state["misses"] = 0
        try:
            age = now - float(json.loads(text)["epoch"])
        except (ValueError, KeyError, TypeError):
            age = None
        if age is None:
            problem = f"The {name} laptop's heartbeat file can't be read."
        elif age > LATE:
            problem = (f"The office guard on {name} last ran {int(age // 60)} minutes ago. "
                       "Its alarms are not running, so problems there won't reach you.")
    if problem:
        first = not state.get("told")
        night = time.localtime(now).tm_hour >= 23 or time.localtime(now).tm_hour < 7
        if first or (now - state["told"] >= REPEAT and not night):  # the first push goes out at any hour
            state["told"] = now
            return f"ARVEX: office guard on {name} is silent", problem
        return None, None
    if state.pop("told", None):
        return f"ARVEX: office guard on {name} is back", f"The office guard on {name} is running again."
    return None, None


def fetch(url: str) -> str | None:
    try:
        with urllib.request.urlopen(url, timeout=FETCH_TIMEOUT) as r:
            return r.read(4096).decode("utf-8", "replace")
    except (OSError, http.client.HTTPException):  # e.g. IncompleteRead when the far laptop drops mid-reply
        return None


def topic(env_path: str | None) -> str:
    found = os.environ.get("ARVEX_NTFY_TOPIC", "")
    if not found and env_path:
        m = re.search(r"^ARVEX_NTFY_TOPIC=([A-Za-z0-9_-]{6,})\s*$", pathlib.Path(env_path).read_text(encoding="utf-8"),
                      re.M)
        found = m[1] if m else ""
    if not re.fullmatch(r"[A-Za-z0-9_-]{6,}", found):
        sys.exit("no ntfy topic found")
    return found


def send(ntfy_topic: str, title: str, msg: str) -> None:
    """One high push: it opens the office thread when tapped and is logged (office_push.py, #2306)."""
    office_push.send(ntfy_topic, title, msg, "heartbeat", "high", env_file=env_path)


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("mode", choices=["watch"])
    ap.add_argument("--url", required=True)
    ap.add_argument("--name", required=True)
    ap.add_argument("--env")
    ap.add_argument("--state", default=str(pathlib.Path(__file__).with_name("heartbeat_watch_state.json")))
    ap.add_argument("--self-name", help="this laptop's name: also runs the battery guard here (#1655)")
    a = ap.parse_args()
    global env_path
    env_path = a.env
    ntfy_topic = topic(a.env)  # fail before anything else, so a missing topic is seen on the first run
    state_path = pathlib.Path(a.state)

    def note(msg: str) -> None:
        with state_path.with_suffix(".log").open("a", encoding="utf-8") as f:
            f.write(f"{time.strftime('%d %b %H:%M')} {msg}\n")

    def push(title: str, msg: str) -> bool:
        try:
            send(ntfy_topic, title, msg)
        except (OSError, http.client.HTTPException) as err:
            note(f"push failed ({type(err).__name__}): {title}")
            return False
        return True

    if a.self_name:
        try:
            import battery_guard  # #1655: this laptop sleeping on battery stops its runners and this watch too
        except ImportError:
            note("battery guard skipped: battery_guard.py is not next to heartbeat.py")
        else:
            # never raises. No pause: PRIVATE's runners are not wired yet (a follow-up to #1655), so at 15% it pushes
            # "pausing needed"; copying gentle_runner.py here does not change that
            battery_guard.check(push, note, a.self_name)
    state = state_file.load(state_path, note, push)  # #1647: a broken file must not stop the watch
    told, text, now = state.get("told"), fetch(a.url), time.time()
    title, msg = judge(text, state, now, a.name)
    if title:
        try:
            send(ntfy_topic, title, msg)
        except (OSError, http.client.HTTPException) as err:
            # A hidden task has no screen: keep the failure in a file. `told` goes back to what it was, so the next
            # run tries again, a lost "back" push as well as a lost "silent" one.
            if told:
                state["told"] = told
            else:
                state.pop("told", None)
            with state_path.with_suffix(".log").open("a", encoding="utf-8") as f:
                f.write(f"{time.strftime('%d %b %H:%M')} push failed ({type(err).__name__}): {title}\n")
        else:
            # Every push that went out is written down too (#1516): on 11 Nov nobody could prove whether the
            # 4:35pm push was sent, because only failures were logged.
            with state_path.with_suffix(".log").open("a", encoding="utf-8") as f:
                f.write(f"{time.strftime('%d %b %H:%M')} pushed: {title}\n")
    try:
        import heartbeat_merges  # #2353: nothing merged for the stuck time while PRs are open
    except ImportError:
        note("merge watch skipped: heartbeat_merges.py or stall_rules.py is not next to heartbeat.py")
    else:
        try:
            heartbeat_merges.check(text, state, now, a.name, push, note, LATE)
        except Exception as err:  # noqa: BLE001 - the watch state above must still be saved
            note(f"merge watch skipped: {type(err).__name__}")
    state_file.save(state_path, state, note)


if __name__ == "__main__":
    main()
