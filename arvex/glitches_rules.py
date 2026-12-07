"""The glitch watcher's pure rules, the log lines they read, and reading the glitch file's rows (#921).
Moved out of `glitches.py` (#1730)."""

from __future__ import annotations

import json
import re
from collections.abc import Callable
from dataclasses import dataclass, field
from datetime import datetime, timedelta
from pathlib import Path

WAIT_REPLY = 15  # seconds after a wake, a correction or a barge-in with no reply (as bug_watch_feed.py)
SLOW_TEXT, SLOW_VOICE = 3.0, 8.0
_SKIP = re.compile(r"failed to read a request|phonemizer: words count")  # known noise, as bug_watch_feed.py
ECHO_RATIO = 3.0  # audio.POSSIBLE_ECHO_RATIO: a cut-in under 3x ARVEX's echo may be ARVEX hearing itself
REPEAT_WINDOW = 120.0  # two "Did you mean...?" within 2 minutes
FACE_GRACE = 5.0  # a face that reloads is back well within this
EXPECTED_CLOSE = 10.0  # a face closing within 10 s of sleep or "close all screens" was asked for
DETAIL_KEEP = 160

# The log lines the rules read, as ARVEX writes them (the template, before its arguments are filled in).
# tests/test_glitches.py checks each one still appears in the module that logs it.
TURN_TIMING = "Turn timing (from %s): text %s, reply %s, voice %.1f s%s"  # assistant_parts/types.py
SPOKEN_TURN = "the end of your pause"
BARGE_LEVEL = "Barge-in: mic level %.4f over threshold %.4f (ARVEX's echo %.4f, room %.4f) "  # audio.py
BARGE_START = "Barge-in: the user started talking, so ARVEX stops."  # assistant_parts/mic.py
HEARD_ASKED = "Heard check: confidence %.2f, asked"
HEARD_CORRECTED = "Heard check: corrected"
HEARD_ANSWERED = ("Heard check: confidence", "Heard check: no")  # read back or dropped: no reply is owed
GOING_TO_SLEEP = "Going to sleep"
SLEEP_COMMAND = "Sleep command"
SCREENS_COMMAND = "Screens command"
OLD_WINDOWS = "Closing ARVEX's old windows"  # main.py, at start-up
FACE_GONE = "Face disconnected (%d open)"  # server.py
FACE_BACK = "Face connected (%d open)"
PHONE_GONE = "Phone disconnected: code %d, %s (%d open)"  # phone.py; the open count is the last value
LOST_SOUND = "Lost the PC's sound"  # echo.py
_PREFIXES = (TURN_TIMING[:12], BARGE_LEVEL[:20], BARGE_START, "Heard check: ", GOING_TO_SLEEP, SLEEP_COMMAND,
             SCREENS_COMMAND, OLD_WINDOWS, FACE_GONE, FACE_BACK, PHONE_GONE)


@dataclass(frozen=True)
class Event:
    """What the taps hand to the rules: never the words, only which line it was and its numbers."""

    t: float  # time.monotonic()
    kind: str  # "log" | "state" | "tick"
    name: str = ""  # a log template, a face state, or "warning" / "error" for other records
    values: tuple = ()  # numbers, counts, a logger name


@dataclass(frozen=True)
class Glitch:
    at: str  # local ISO time with offset
    kind: str
    detail: dict = field(default_factory=dict)

    def line(self) -> str:
        return json.dumps({"at": self.at, "kind": self.kind, "detail": self.detail}, ensure_ascii=False)


def _now() -> datetime:
    return datetime.now().astimezone()


def _seconds(text: object) -> float | None:
    """"1.2 s" -> 1.2; "-" (a step that didn't happen) -> None."""
    try:
        return float(str(text).split()[0])
    except (ValueError, IndexError):
        return None


def safe_template(msg: object) -> str:
    """A log template for the file: up to its first colon (what follows may be user words), capped."""
    return str(msg).split(":", 1)[0].rstrip()[:DETAIL_KEEP]


class Rules:
    """Turns ARVEX's events into glitches. Pure: no threads, no files, a clock only through the events."""

    def __init__(self, wall: Callable[[], datetime] = _now) -> None:
        self.wall = wall
        self.pending: tuple[float, str] | None = None  # (since, after what) while a reply is owed
        self.asked: list[float] = []
        self.last_close_ok = float("-inf")  # the last sleep, "close all screens" or start-up window close
        self.face_gone: float | None = None
        self.now = 0.0

    def _glitch(self, at_t: float, kind: str, **detail) -> Glitch:
        at = self.wall() - timedelta(seconds=max(0.0, self.now - at_t))
        return Glitch(at.isoformat(timespec="seconds"), kind, detail)

    def feed(self, ev: Event) -> list[Glitch]:
        self.now = max(self.now, ev.t)
        out = self._timed(ev.t)
        if ev.kind == "state":
            out += self._state(ev)
        elif ev.kind == "log":
            out += self._log(ev)
        return out

    def _timed(self, t: float) -> list[Glitch]:
        out = []
        if self.pending is not None and t - self.pending[0] >= WAIT_REPLY:
            since, after = self.pending
            out.append(self._glitch(since + WAIT_REPLY, "no_reply", after=after, waited_s=WAIT_REPLY))
            self.pending = None
        if self.face_gone is not None and t - self.face_gone >= FACE_GRACE:
            if self.face_gone - self.last_close_ok > EXPECTED_CLOSE:
                out.append(self._glitch(self.face_gone, "face_closed"))
            self.face_gone = None
        return out

    def _state(self, ev: Event) -> list[Glitch]:
        state = ev.name
        if state == "thinking":
            if self.pending is None:  # Dilshan said something; a wake alone never gets here
                self.pending = (ev.t, "thinking")
        elif state in ("speaking", "sleeping"):
            self.pending = None
            if state == "sleeping":
                self.last_close_ok = ev.t
        elif self.pending is not None and self.pending[1] == "thinking":
            self.pending = None  # back to listening or idle without a reply owed (noise, nothing to say)
        return []

    def _log(self, ev: Event) -> list[Glitch]:
        msg, v, t = ev.name, ev.values, ev.t
        out: list[Glitch] = []
        if msg == TURN_TIMING:
            self.pending = None
            if len(v) >= 4 and v[0] == SPOKEN_TURN:  # typed turns are never flagged, as in the feed
                text_s, voice_s = _seconds(v[1]), round(float(v[3]), 1)
                slow = ("voice" if voice_s >= SLOW_VOICE
                        else "text" if text_s is not None and text_s >= SLOW_TEXT else None)
                if slow is not None:
                    out.append(self._glitch(t, "slow_turn", slow=slow, voice_s=voice_s, text_s=text_s))
        elif msg.startswith(BARGE_LEVEL[:20]) and len(v) >= 3:
            mic, echo = float(v[0]), float(v[2])
            if echo > 0 and mic < ECHO_RATIO * echo:
                out.append(self._glitch(t, "self_barge_in", mic=round(mic, 4), echo=round(echo, 4)))
        elif msg == BARGE_START:
            self.pending = (t, "barge_in")
        elif msg == HEARD_CORRECTED:
            self.pending = (t, "corrected")
        elif msg.startswith(HEARD_ANSWERED):
            self.pending = None
            if msg == HEARD_ASKED:
                self.asked = [a for a in self.asked if t - a < REPEAT_WINDOW] + [t]
                if len(self.asked) >= 2:
                    out.append(self._glitch(t, "repeat_did_you_mean", count=len(self.asked),
                                            within_s=round(t - self.asked[0], 1)))
        elif msg in (GOING_TO_SLEEP, SLEEP_COMMAND) or msg.startswith((SCREENS_COMMAND, OLD_WINDOWS)):
            self.pending = None
            self.last_close_ok = t
        elif msg == FACE_GONE:
            if v and v[0] == 0:
                self.face_gone = t
        elif msg == FACE_BACK:
            self.face_gone = None
        elif msg == PHONE_GONE:
            if v and v[-1] == 0:
                out.append(self._glitch(t, "phone_dropped"))
        elif msg.startswith(LOST_SOUND):
            out.append(self._glitch(t, "recorder_stopped"))
        elif msg in ("warning", "error") and len(v) >= 2:
            out.append(self._glitch(t, msg, logger=str(v[0]), message=str(v[1])))
        return out


def parse_at(at: object) -> datetime | None:
    try:
        when = datetime.fromisoformat(str(at))
    except ValueError:
        return None
    return when if when.tzinfo else when.astimezone()


def _read_rows(path: Path) -> list[dict]:
    """The glitch lines, oldest first. Missing file: none. Bad lines are skipped. Other read errors raise."""
    try:
        text = path.read_text(encoding="utf-8")
    except FileNotFoundError:
        return []
    rows = []
    for line in text.splitlines():
        try:
            row = json.loads(line)
        except ValueError:
            continue
        if isinstance(row, dict) and isinstance(row.get("kind"), str) and parse_at(row.get("at")) is not None:
            rows.append(row)
    return rows
