"""What ARVEX may ask the iPhone to do through the Siri Shortcut (#191), and the one place that cleans it.

An action is a small dict the Shortcut acts on itself. The PC never sends a text or makes a call. Only these
kinds exist, only these fields, each a plain length-capped string. Everything else is dropped, so words from
Claude (or from a web page it read) can never smuggle in a new kind of action. A call may also carry `via`
and the contact's `number`, which skills/phone_tasks.py fills in from data/contacts.toml only, never from
Claude (#121). A message may carry `via`: `whatsapp` sends it through WhatsApp's own Shortcut action instead of
Messages (#18). Some fields take only a few fixed words (FIELD_CHOICES), such as Do Not Disturb `on` or `off`
(#122). A timer's `duration` ("8 minutes") is checked here and sent as whole seconds in digits ("480") (#17).
"""

from __future__ import annotations

import re
import unicodedata
from datetime import datetime, timedelta

from .phone_spoken import _ordinal, spoken_clock, spoken_day, spoken_duration  # noqa: F401

# kind -> {field: maximum characters}; every field is required
ACTION_FIELDS: dict[str, dict[str, int]] = {
    "message": {"to": 60, "text": 300},
    "call": {"to": 60},
    "reminder": {"text": 200, "when": 40},
    "alarm": {"when": 40},
    "open_app": {"app": 40},
    "directions": {"to": 80},  # the place as said ("home"): Maps finds it, the PC never stores an address
    "focus": {"state": 3},  # Do Not Disturb only; a FIELD_CHOICES field ignores this cap and is matched whole
    "event": {"title": 120, "start": 25},  # start is a local ISO date-time; a bad one means no action (#9)
    "timer": {"duration": 40},  # "8 minutes" or "480", sent as seconds; not a length means no action (#17)
}
# kind -> {field: maximum characters}; a missing or bad optional field is dropped, the action is kept (#121)
OPTIONAL_FIELDS: dict[str, dict[str, int]] = {
    "message": {"via": 10},
    "call": {"number": 32, "via": 10},
    "directions": {"mode": 10},
    "event": {"end": 25, "all_day": 3},
    "timer": {"label": 40},
}
CALL_VIA = ("phone", "facetime")  # the Shortcut's Call or FaceTime; a call without a good `via` is "phone"
MESSAGE_VIA = ("messages", "whatsapp")  # Send Message or WhatsApp's Send Message; without a good `via`, Messages
DIRECTIONS_MODES = ("driving", "walking", "transit")  # without a good `mode` Maps uses its own default
FOCUS_STATES = ("on", "off")
# kind -> {field: the only words it may hold}, matched lower-cased. Another word in a required field means no
# action; in an optional field it is dropped.
FIELD_CHOICES: dict[str, dict[str, tuple[str, ...]]] = {
    "message": {"via": MESSAGE_VIA},
    "call": {"via": CALL_VIA},
    "directions": {"mode": DIRECTIONS_MODES},
    "focus": {"state": FOCUS_STATES},
    "event": {"all_day": ("yes", "no")},
}
_NUMBER = re.compile(r"\+?[0-9 ().-]+")
# A text or call reaches another person; an event reaches nobody, but the date it resolved to has to be heard.
# All are read back and held for a yes before the phone gets them.
NEEDS_YES = ("message", "call", "event")
EVENT_LENGTH = timedelta(hours=1)  # an event with no end lasts this long
_LOCAL_TIME = re.compile(r"\d{4}-\d{2}-\d{2}T\d{2}:\d{2}(?::\d{2})?")
TIMER_MAX_SECONDS = 24 * 60 * 60
_UNIT_SECONDS = {"h": 3600, "hr": 3600, "hrs": 3600, "hour": 3600, "hours": 3600,
                 "m": 60, "min": 60, "mins": 60, "minute": 60, "minutes": 60,
                 "s": 1, "sec": 1, "secs": 1, "second": 1, "seconds": 1}
_DURATION_PART = re.compile(r"(\d+(?:\.\d+)?|an?)\s*([a-z]+)", re.ASCII)


def _plain(value: object, limit: int) -> str:
    """One line of plain text: control characters become spaces, whitespace is squeezed, then the cap."""
    if not isinstance(value, str):
        return ""
    text = "".join(" " if unicodedata.category(ch).startswith("C") else ch for ch in value)
    return " ".join(text.split())[:limit].strip()


def local_time(value: object) -> datetime | None:
    """A naive local ISO date-time ("2026-11-06T13:00", seconds allowed), or None. An offset or a bare date is no."""
    if not isinstance(value, str) or not _LOCAL_TIME.fullmatch(value):
        return None
    try:
        return datetime.fromisoformat(value).replace(second=0)
    except ValueError:
        return None


def timer_seconds(value: object) -> int | None:
    """Whole seconds from "480", "8 minutes", "1 hour 30 minutes" or "an hour", or None.

    Each unit at most once, only "and" or a comma between; under a second or over 24 hours is None.
    """
    if not isinstance(value, str) or len(value) > ACTION_FIELDS["timer"]["duration"]:
        return None
    text = value.strip().casefold()
    if text.isascii() and text.isdigit():
        total = float(text)
    else:
        rest = re.sub(r"\s*(?:,|\band\b)\s*", " ", text).strip()
        parts = list(_DURATION_PART.finditer(rest))
        if not parts or " ".join(part.group(0) for part in parts) != rest:
            return None
        units = [_UNIT_SECONDS.get(part.group(2)) for part in parts]
        if None in units or len(set(units)) != len(units):
            return None
        total = sum((1.0 if part.group(1) in ("a", "an") else float(part.group(1))) * unit
                    for part, unit in zip(parts, units, strict=True))
    seconds = round(total)
    return seconds if 1 <= seconds <= TIMER_MAX_SECONDS else None


def event_times(action: dict) -> tuple[datetime, datetime, bool]:
    """(start, end, all_day) of a cleaned event. Without an end it lasts EVENT_LENGTH; all-day runs to midnight."""
    start = local_time(action["start"])
    assert start is not None  # clean_action keeps only a good start
    if action.get("all_day") == "yes":
        return start, start + timedelta(days=1), True
    end = local_time(action.get("end"))
    return start, end if end is not None else start + EVENT_LENGTH, False


def clean_action(raw: object) -> dict | None:
    """The allow-listed form of `raw`, or None for an unknown kind, a non-dict or a missing field."""
    if not isinstance(raw, dict):
        return None
    kind = raw.get("kind")
    fields = ACTION_FIELDS.get(kind) if isinstance(kind, str) else None
    if fields is None:
        return None
    choices = FIELD_CHOICES.get(kind, {})
    action = {"kind": kind}
    for name, limit in fields.items():
        if name in choices:  # matched whole, never capped first: "on and more" must not become "on"
            value = _plain(raw.get(name), 40).casefold()
            value = value if value in choices[name] else ""
        elif name == "duration":  # never capped first either: a cut length would ring at the wrong time
            seconds = timer_seconds(_plain(raw.get(name), limit + 1))
            value = str(seconds) if seconds is not None else ""
        else:
            value = _plain(raw.get(name), limit)
        if not value:
            return None
        action[name] = value
    for name, limit in OPTIONAL_FIELDS.get(kind, {}).items():
        value = raw.get(name)
        if not isinstance(value, str) or len(value) > limit:  # never cut a number short: it would ring someone else
            continue
        value = _plain(value, limit)
        if name in choices:
            value = value.casefold()
            if value not in choices[name]:
                continue
        if name == "end" and local_time(value) is None:
            continue
        if name == "number" and not (_NUMBER.fullmatch(value) and sum(ch.isdigit() for ch in value) >= 3):
            continue
        action[name] = value
    if kind == "call":
        action.setdefault("via", CALL_VIA[0])
    if kind == "message" and action.get("via") != "whatsapp":
        action.pop("via", None)  # plain Messages: the action stays as it was before #18
    if kind == "event":
        start = local_time(action["start"])
        if start is None:
            return None
        end = local_time(action.get("end"))
        action["start"] = f"{start:%Y-%m-%dT%H:%M}"
        if action.pop("all_day", "no") == "yes":  # a whole day: midnight to midnight, whatever else was said
            action.update(start=f"{start:%Y-%m-%d}T00:00", all_day="yes")
            action.pop("end", None)
        elif end is not None and end > start:
            action["end"] = f"{end:%Y-%m-%dT%H:%M}"
        else:
            action.pop("end", None)
    return action


def _event_line(action: dict, now: datetime) -> str:
    title = action["title"].rstrip(".? ") or action["title"]
    title = title[:1].upper() + title[1:]
    start, end, all_day = event_times(action)
    if all_day:
        return f"{title}, all day {spoken_day(start, now)}. Add it?"
    if "end" not in action:
        return f"{title}, {spoken_day(start, now)} at {spoken_clock(start)}, for an hour. Add it?"
    if end.date() != start.date():
        return (f"{title}, {spoken_day(start, now)} at {spoken_clock(start)} until "
                f"{spoken_day(end, now)} at {spoken_clock(end)}. Add it?")
    return f"{title}, {spoken_day(start, now)} from {spoken_clock(start)} to {spoken_clock(end)}. Add it?"


def read_back(action: dict, now: datetime | None = None) -> str:
    """What ARVEX says before a message, call or event is released: built from the action itself, never from Claude.

    `now` is the PC's local time, for "today" and "tomorrow" in an event.
    """
    if action["kind"] == "event":
        return _event_line(action, now or datetime.now())
    if action["kind"] == "message":
        verb = "WhatsApp " if action.get("via") == "whatsapp" else "Text "
        return verb + action["to"] + ': "' + action["text"] + '". Send it?'
    verb = "FaceTime " if action.get("via") == "facetime" else "Call "
    return verb + action["to"] + ". Go ahead?"
