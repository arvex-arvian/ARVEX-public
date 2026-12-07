"""The phone links and push texts for a Short or a long video, and the one-push-per-Short gate (#1052, #1064,
#1114), split out of `preview.py` (#1767). `from arvex.youtube.preview import X` still works for every name here."""

from __future__ import annotations

import re
import threading
import time
from collections.abc import Callable
from pathlib import Path

from . import channels
from .preview_base import FOLDER_RE, NO_CHANNEL, _read, _text, _write_atomic, channel_of

QUESTION_MAX = 120  # the question comment in the "Short ready" push; 15 words fit with room
PUSHED = "pushed.json"
PUSH_GAP = 600.0  # seconds: no second "Short ready" push for the same Short within this
PUSHED_KEPT = 200
_HOST = re.compile(r"^[a-z0-9]([a-z0-9-]*[a-z0-9])?(\.[a-z0-9]([a-z0-9-]*[a-z0-9])?)+(:\d{1,5})?$")
_PUSH_LOCK = threading.Lock()


def push_link(host: str, short_id: str) -> str:
    """The phone link for a Short, or "" without a usable ARVEX_PHONE_HOST. The id goes after #, so it never
    reaches a server log."""
    host = host.strip().lower()
    if not host or not _HOST.fullmatch(host) or not FOLDER_RE.fullmatch(short_id):
        return ""
    return f"https://{host}/#short={short_id}"


def push_text(script: dict, short_id: str, host: str) -> str:
    """The channel, the topic, the question comment to approve (#1305) and the link: no other script text, no file
    paths or tokens."""
    channel = channel_of(script)
    head = "Short ready" if channel == NO_CHANNEL else f"{channel} Short ready"
    topic = _text(script.get("topic"), 80).rstrip(".") or "a new Short"
    question = _text(script.get("question"), QUESTION_MAX)
    asked = f" Question: \"{question}\"" if question else ""
    link = push_link(host, short_id)
    return f"{head}: {topic}.{asked} Pick A, B or C." + (f" {link}" if link else "")


def storyboard_push_text(script: dict, short_id: str, host: str) -> str:
    """The "Storyboard ready" push (#1064): the channel, the topic and the link, never script text or prompts."""
    channel = channel_of(script)
    found = channels.by_id(channel)
    head = f"{found.name} storyboard ready" if found else "Storyboard ready"
    topic = _text(script.get("topic"), 80).rstrip(".") or "a new Short"
    link = push_link(host, short_id)
    return f"{head}: {topic}. Waiting for your OK." + (f" {link}" if link else "")


def claim_push(root: Path, short_id: str, clock: Callable[[], float] = time.time) -> bool:
    """True when no push went out for `short_id` in the last PUSH_GAP seconds, and records this one. Saved in
    `pushed.json`, so a restart doesn't push twice. A file that can't be read counts as empty."""
    with _PUSH_LOCK:
        now = clock()
        data = _read(root / PUSHED)
        pushed = {k: float(v) for k, v in data.items() if isinstance(k, str) and isinstance(v, (int, float))} \
            if isinstance(data, dict) else {}
        if now - pushed.get(short_id, -PUSH_GAP - 1) < PUSH_GAP:
            return False
        pushed[short_id] = now
        kept = dict(sorted(pushed.items(), key=lambda kv: kv[1])[-PUSHED_KEPT:])
        root.mkdir(parents=True, exist_ok=True)
        _write_atomic(root / PUSHED, kept)
        return True


def long_push_link(host: str, long_id: str) -> str:
    """The phone link for a long video, or "" without a usable ARVEX_PHONE_HOST. The id goes after #, and no token
    or API path is ever in it: the phone page asks for the video with its own device token."""
    host = host.strip().lower()
    if not host or not _HOST.fullmatch(host) or not FOLDER_RE.fullmatch(long_id):
        return ""
    return f"https://{host}/#long={long_id}"


def long_push_text(script: dict, long_id: str, host: str) -> str:
    """The topic and the link: never script text, file paths or tokens."""
    topic = _text(script.get("topic"), 80).rstrip(".") or "a new video"
    link = long_push_link(host, long_id)
    return f"Nova long video ready: {topic}. Have a look." + (f" {link}" if link else "")
