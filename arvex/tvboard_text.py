"""The TV board's limits, text safety and card shapes (#84). Moved out of `tvboard.py` (#1730)."""

from __future__ import annotations

import re
from dataclasses import dataclass
from datetime import datetime
from typing import Any, Literal

from .monitors import nickname_numbers
from .vault.redact import REDACTOR

TV_NAME = "tv"  # the nickname, in ARVEX_MONITOR_NAMES or spoken, of the screen "the TV" means

MAX_TV_TEXT = 120  # the whole alert, cut on the server, never in the browser
MAX_TITLE = 40
HOLD_SECONDS = 20  # a normal card, and a finished job row, stay this long; an urgent card stays until dismissed
MAX_CARDS = 3  # older cards collapse into the "last alert" line
MAX_JOB_ROWS = 3
MAX_JOBS_KEPT = 20  # finished rows kept for the TV; running ones are capped by JobManager
PRIVATE_SECONDS = 15 * 60  # a guest voice heard this recently keeps alert text off the TV
MONITOR_CACHE_SECONDS = 30.0  # Windows can renumber a Miracast TV: read the screens again at most this often
MONITOR_READ_TIMEOUT = 2.0
MASKED = "[hidden]"

_DIGITS = re.compile(r"\d{6,}")
_TOKEN = re.compile(r"[A-Za-z0-9_\-]{20,}")
_TITLE_SPLIT = re.compile(r": | - ")  # not a bare ":", so "9:30" and "https://" stay whole

Target = Literal["face", "side"]


def configured_tv(settings: Any) -> int | None:
    """The TV's screen from the settings: ARVEX_TV_SCREEN, else the `tv` nickname in ARVEX_MONITOR_NAMES (#82).
    A spoken "the TV is screen 5" (data/screens.json) beats both."""
    number = str(getattr(settings, "tv_screen", "") or "")
    if number.isdecimal():
        return int(number)
    return nickname_numbers(str(getattr(settings, "monitor_names", "") or "")).get(TV_NAME)


def tv_safe(text: str) -> str:
    """Alert text fit for a living-room screen: vault values, codes and tokens masked, at most 120 characters."""
    text = REDACTOR.scrub(" ".join(str(text).split()))
    text = _DIGITS.sub(MASKED, text)
    text = _TOKEN.sub(MASKED, text)
    return text[:MAX_TV_TEXT].strip()


def split_title(text: str) -> tuple[str, str]:
    """("CI failed", "arvex main: tests red") for "CI failed: arvex main: tests red"; ("ARVEX", text) with no title."""
    m = _TITLE_SPLIT.search(text)
    if m is not None:
        title, body = text[:m.start()].strip(), text[m.end():].strip()
        if title and len(title) <= MAX_TITLE and body:
            return title, body
    return "ARVEX", text


@dataclass
class Card:
    id: str
    title: str
    text: str
    at: float  # epoch seconds
    urgent: bool

    def message(self, private: bool, count: int) -> dict:
        if private:
            return {"type": "alert", "id": self.id, "private": True, "count": count, "at": int(self.at),
                    "urgent": self.urgent}
        return {"type": "alert", "id": self.id, "title": self.title, "text": self.text, "at": int(self.at),
                "urgent": self.urgent, "hold_s": 0 if self.urgent else HOLD_SECONDS}


@dataclass
class JobRow:
    id: str
    title: str
    status: str
    until: float | None = None  # epoch seconds a finished row drops off; None while running


def _spoken_time(at: float) -> str:
    t = datetime.fromtimestamp(at)
    return f"{t.hour % 12 or 12}:{t.minute:02d}"
