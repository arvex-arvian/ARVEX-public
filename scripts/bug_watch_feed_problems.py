"""Bug watch feed: the problem list from the log and crash.log (moved out of bug_watch_feed.py in #1772)."""

from __future__ import annotations

import re
from datetime import datetime
from pathlib import Path

from bug_watch_feed_log import (
    _ANSWERED,
    _CRASH,
    _CRASH_START,
    _EXPECT,
    _PHONE,
    _SKIP,
    EVENTS_HOURS,
    EVENTS_KEEP,
    PHONE_KEEP,
    SLOW_TEXT,
    SLOW_VOICE,
    WAIT_REPLY,
    _set_state,
    measure,
    new_metrics,
    read_tail,
    stamp,
)

LOG_LINE_KEEP = 160


def safe_log_line(line: str, level_end: int) -> str:
    """A WARNING/ERROR line for the feed, which is served on the tailnet: the time, level and logger name, then the
    message only up to its first colon (what follows may be user words: "Bad arguments for tool x: ..."), capped."""
    head, rest = line[:level_end], line[level_end:]
    logger, sep, message = rest.partition(": ")
    if not sep:  # not the "logger: message" shape: keep nothing we can't vouch for
        return head.rstrip()[:LOG_LINE_KEEP]
    return f"{head}{logger}: {message.split(':', 1)[0].rstrip()}"[:LOG_LINE_KEEP]


def find_problems(lines: list[tuple[float, str]], now: float) -> list[dict]:
    """The page's problem list from log lines in time order: errors, warnings, starts, phone drops, slow or missing
    replies, likely self cut-offs, repeated heard checks and a face closed without sleep."""
    out: list[dict] = []

    def add(t: float, kind: str, line: str) -> None:
        out.append({"at": t, "kind": kind, "line": line})

    pending = None  # (time, line) waiting for a reply
    heard: list[float] = []
    last_sleep, last_turn, face_gone = 0.0, 0.0, None
    for t, line in lines:
        if pending and t - pending[0] > WAIT_REPLY:
            add(pending[0] + WAIT_REPLY, "NO REPLY", f"NO REPLY {WAIT_REPLY}s after: {pending[1]}")
            pending = None
        if face_gone and t - face_gone[0] > 5:
            if face_gone[0] - last_sleep > 10:
                add(face_gone[0], "FACE CLOSED", f"FACE CLOSED without sleep: {face_gone[1]}")
            face_gone = None
        phone = _PHONE.match(line)
        level = None if phone else re.search(r" (ERROR|WARNING|CRITICAL) ", line)
        if phone:  # the phone's own events (#1099), placed when they happened, not when a reconnect sent them
            queued = float(phone[3]) if phone[3] else 0.0
            add(t - queued, "PHONE" if phone[1] == "INFO" else "WARNING", line[:LOG_LINE_KEEP])
        elif level:
            add(t, "ERROR" if level[1] == "CRITICAL" else level[1], safe_log_line(line, level.end()))
        elif re.search(r"Phone disconnected|ARVEX started", line):
            add(t, "EVENT", line)
        b = re.search(r"Barge-in: mic level ([\d.]+) .*echo ([\d.]+)", line)
        # near the echo level, or within 1.2 s of ARVEX starting to speak, is most likely ARVEX hearing itself (#927)
        if b and (float(b[1]) < 3 * float(b[2]) or t - last_turn < 1.2):
            add(t, "SELF CUT-OFF", f"SELF CUT-OFF? {line}")
        if "Turn timing" in line:
            last_turn = t
        if re.search(r"Going to sleep|Sleep command|Screens command: off", line):
            last_sleep = t
        if "Face disconnected" in line:
            face_gone = (t, line)
        if "Heard check: confidence" in line and "asked" in line:
            heard = [h for h in heard if t - h < 120] + [t]
            if len(heard) >= 2:
                add(t, "HEARD CHECKS", f"HEARD CHECKS x{len(heard)} in 2 min: {line}")
        r = re.search(r"text ([\d.]+) s.*voice ([\d.]+) s", line)
        if r and (float(r[1]) >= SLOW_TEXT or float(r[2]) >= SLOW_VOICE):
            add(t, "SLOW", f"SLOW: {line}")
        if _ANSWERED.search(line):
            pending = None
        if _EXPECT.search(line):
            pending = (t, line)
    if pending and now - pending[0] > WAIT_REPLY:
        add(pending[0] + WAIT_REPLY, "NO REPLY", f"NO REPLY {WAIT_REPLY}s after: {pending[1]}")
    return out


def crash_events(path: Path, since: float) -> list[dict]:
    """Fatal crashes in crash.log. It has no time per crash, so each one is dated by the start of its run."""
    out, started = [], None
    for line in read_tail(path, 2**20):
        if m := _CRASH_START.match(line):
            try:
                started = datetime.strptime(m[1], "%Y-%m-%d %H:%M:%S").timestamp()
            except ValueError:
                started = None
        elif (m := _CRASH.match(line)) and started is not None and started >= since:
            when = datetime.fromtimestamp(started)
            text = f"ARVEX crashed (run started {when:%d %b %H:%M}): {m[1]}"
            out.append({"at": started, "kind": "CRASH", "line": text})
    return out


def read_log(root: Path, now: float, threshold: float = 0.45) -> tuple[dict, list[dict], bool]:
    """Today's metrics, the last day's problems, and whether the log was readable at all."""
    path = root / "logs" / "arvex.log"
    raw = read_tail(path)
    today = datetime.fromtimestamp(now).strftime("%Y-%m-%d")
    since = now - EVENTS_HOURS * 3600
    m = new_metrics(threshold)
    lines = []
    for line in raw:
        t = stamp(line)
        if t is None or _SKIP.search(line):
            continue
        line = line.rstrip()
        if line.startswith(today):
            measure(m, line, t)
        if t >= since - WAIT_REPLY:
            lines.append((t, line))
    events = [e for e in find_problems(lines, now) if e["at"] >= since]
    events += crash_events(root / "logs" / "crash.log", since)
    events.sort(key=lambda e: e["at"])
    phone = [e for e in events if e["kind"] == "PHONE"][-PHONE_KEEP:]
    others = [e for e in events if e["kind"] != "PHONE"][-EVENTS_KEEP:]
    return m, sorted(phone + others, key=lambda e: e["at"]), path.is_file()


def finish_state(m: dict, running: bool, now: float) -> None:
    """The log has no "finished speaking" line (replies rarely run past 10 s), and a closed ARVEX writes nothing."""
    if m["state"] == "Speaking" and m["states"] and now - m["states"][-1][0] > 10:
        _set_state(m, "Awake", now)
    if not running:
        _set_state(m, "Closed", now)
