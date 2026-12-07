"""Bug watch feed: reading ARVEX's log into today's metrics (moved out of bug_watch_feed.py in #1772)."""

from __future__ import annotations

import os
import re
from datetime import datetime
from pathlib import Path

LOG_TAIL_BYTES = 8 * 2**20  # the newest 8 MB of arvex.log is far more than one day
KEEP = 400  # points kept per metric chart (a whole day of turns)
EVENTS_KEEP = 300
PHONE_KEEP = 50  # the phone's routine INFO rows get their own budget so they never push problems out (#1099)
EVENTS_HOURS = 24
WAIT_REPLY = 15  # seconds after a correction or barge-in with no reply line
SLOW_TEXT, SLOW_VOICE = 3.0, 8.0

_STAMP = re.compile(r"^(\d{4}-\d\d-\d\d \d\d:\d\d:\d\d,\d{3}) ")
_SKIP = re.compile(r"failed to read a request|phonemizer: words count")
_ANSWERED = re.compile(r"Turn timing|Going to sleep|Heard check: (confidence|no)|Sleep command|Screens command")
_EXPECT = re.compile(r"Heard check: corrected|Barge-in: the user started")  # a wake alone may be silence
_STATES = (  # what ARVEX is doing, read from its log
    (re.compile(r"ARVEX started"), "Starting"),
    (re.compile(r"ARVEX is ready|Waking up|Heard check: (corrected|no)"), "Awake"),
    (re.compile(r"Going to sleep"), "Asleep"),
    (re.compile(r"Heard check: confidence"), "Checking"),
    (re.compile(r"Barge-in: the user started"), "Listening"),
    (re.compile(r"Turn timing"), "Speaking"),
)
# A phone event line from arvex/phone_events.py, only from its own logger and only in its exact shape (#1099)
_PHONE = re.compile(r"^\S+ \S+ (INFO|WARNING) +arvex\.phone: (\[phone\] [A-Za-z0-9 ._-]+ "
                    r"\(phone [0-9]{2}\.[0-9]{2}\.[0-9]{2}\.[0-9]{3}(?:, queued ([0-9]{1,3}\.[0-9]) s)?\))$")
_CRASH_START = re.compile(r"^--- ARVEX process \d+ started (\d{4}-\d\d-\d\d \d\d:\d\d:\d\d) ---")
_CRASH = re.compile(r"^(Windows fatal exception: .+|Fatal Python error: .+)")


# ---- the log ----------------------------------------------------------------------------------------------------

def stamp(line: str) -> float | None:
    m = _STAMP.match(line)
    if not m:
        return None
    try:
        return datetime.strptime(m[1], "%Y-%m-%d %H:%M:%S,%f").timestamp()
    except ValueError:
        return None


def read_tail(path: Path, limit: int = LOG_TAIL_BYTES) -> list[str]:
    try:
        with open(path, "rb") as f:
            f.seek(0, os.SEEK_END)
            size = f.tell()
            f.seek(max(0, size - limit))
            data = f.read()
    except OSError:
        return []
    lines = data.decode("utf-8", errors="replace").splitlines()
    return lines[1:] if size > limit else lines  # the first line of a cut read is a half line


def new_metrics(threshold: float = 0.45) -> dict:
    return {"turns": [], "heard": [], "voice": [], "barge": [], "mic_bg": [], "echo": [], "tokens": [],
            "count": {"wakes": 0, "sleeps": 0, "starts": 0, "typed": 0, "spoken": 0, "corrected": 0, "no": 0},
            "started_at": None, "echo_on": None, "echo_delay": None, "phone": False, "face": False,
            "whisper": None, "threshold": threshold, "state": None, "states": []}


def _push(m: dict, key: str, item) -> None:
    m[key].append(item)
    del m[key][:-KEEP]


def _set_state(m: dict, state: str, t: float) -> None:
    if m["state"] != state:
        m["state"] = state
        _push(m, "states", [t, state])


def measure(m: dict, line: str, t: float) -> None:
    """Update the metrics from one log line (the same rules as the old watcher)."""
    for pattern, state in _STATES:
        if pattern.search(line):
            _set_state(m, state, t)
            break
    c = m["count"]
    if r := re.search(r"Turn timing \(from (the end of your pause|your typed message)\): text (?:([\d.]+) s|-), "
                      r"reply ([\d.]+) s, voice ([\d.]+) s", line):
        typed = r[1] != "the end of your pause"
        c["typed" if typed else "spoken"] += 1
        _push(m, "turns", [t, None if typed or r[2] is None else float(r[2]), float(r[3]), float(r[4]), typed])
    elif r := re.search(r"Heard: speech ([\d.]+) s, mic peak ([\d.]+), mic average ([\d.]+), room ([\d.]+), "
                        r"confidence ([\d.]+|n/a)", line):  # every spoken turn, numbers only (#922)
        sure = None if r[5] == "n/a" else float(r[5])
        _push(m, "voice", [t, float(r[1]), float(r[2]), float(r[3]), float(r[4]), sure])
    elif r := re.search(r"Heard check: confidence ([\d.]+)", line):
        _push(m, "heard", [t, float(r[1])])
    elif "Heard check: corrected" in line:
        c["corrected"] += 1
    elif "Heard check: no" in line:
        c["no"] += 1
    elif r := re.search(r"Barge-in: mic level ([\d.]+) over threshold ([\d.]+) "
                        r"\(ARVEX's echo ([\d.]+), room ([\d.]+)\)", line):
        _push(m, "barge", [t, float(r[1]), float(r[2]), float(r[3]), float(r[4])])
    elif r := re.search(r"Microphone background level: ([\d.]+)", line):
        _push(m, "mic_bg", [t, float(r[1])])
    elif r := re.search(r"Echo delay (\d+) ms \(confidence ([\d.]+)\)", line):
        _push(m, "echo", [t, int(r[1]), float(r[2])])
        m["echo_delay"] = int(r[1])
    elif r := re.search(r"Claude read (\d+) tokens from the cache, wrote (\d+) to it, (\d+) new", line):
        _push(m, "tokens", [t, int(r[1]), int(r[2]), int(r[3])])
    elif "Echo cancelling on" in line:
        m["echo_on"] = True
    elif "Lost the PC's sound" in line:
        m["echo_on"] = False
    elif "ARVEX started" in line:
        c["starts"] += 1
        m["started_at"], m["phone"], m["face"] = t, False, False
    elif r := re.search(r"Loading Whisper model '([^']+)'", line):
        m["whisper"] = r[1]
    elif "Waking up" in line:
        c["wakes"] += 1
    elif "Going to sleep" in line:
        c["sleeps"] += 1
    elif r := re.search(r"Phone (dis)?connected \((\d+) open\)", line):
        m["phone"] = int(r[2]) > 0
    elif r := re.search(r"Face (dis)?connected \((\d+) open\)", line):
        m["face"] = int(r[2]) > 0
