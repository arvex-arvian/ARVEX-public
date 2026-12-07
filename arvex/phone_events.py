"""Phone-side events in ARVEX's log (#1099): what the phone page saw (a clip cut off, a dropped socket, a mic error,
an iOS call or Siri taking the sound), so a problem on the phone shows up next to the PC's own lines.

The phone sends `{"type": "phone_event", ...}` over its paired socket. Only the fields below are ever read, each
against an allow-list, so no speech, text, token or device name can reach the log. Nothing here reaches the hub.
"""

from __future__ import annotations

import logging
import re
from dataclasses import dataclass, field
from datetime import datetime

log = logging.getLogger("arvex.phone")

# event -> (the words in the log line, the level)
EVENTS = {
    "audio_start": ("audio start", logging.INFO),
    "audio_end": ("audio end", logging.INFO),
    "audio_interrupted": ("audio interrupted", logging.WARNING),
    "ws_reconnect": ("socket reconnect", logging.WARNING),  # sent once the link is back after a drop
    "mic_denied": ("mic denied", logging.WARNING),
    "mic_error": ("mic error", logging.WARNING),
    "session_begin": ("audio session interrupted", logging.INFO),
    "session_end": ("audio session back", logging.INFO),
    "page_hidden": ("page hidden", logging.INFO),
    "page_visible": ("page visible", logging.INFO),
    # hands-free (#1970): the screen couldn't be kept on, and how long a spoken turn took (numbers only)
    "wake_lock_failed": ("screen lock refused", logging.WARNING),
    "voice_latency": ("voice latency", logging.INFO),
}
REASONS = frozenset({
    "audio-session", "page-hidden", "socket-drop", "stopped", "barge-in", "clip-missing", "decode-failed",
    "context-suspended", "unsupported",
    # the mic: a DOMException's name, never its message (that can hold the device's label)
    "NotAllowedError", "NotFoundError", "NotReadableError", "OverconstrainedError", "AbortError", "SecurityError",
})
_FALLBACK = re.compile(r"[A-Za-z0-9 ._-]{1,40}")  # no colons, newlines or anything that could fake a log line
OTHER = "other"
# a JavaScript Date.now() in ms, from 2000 to 2100: outside that, datetime can overflow (or raise on Windows)
MIN_AT, MAX_AT = 946_684_800_000, 4_102_444_800_000
MAX_AGE_MS = 10 * 60 * 1000
MAX_OFFLINE_S = 86400
MAX_TURN_MS = 120_000  # voice_latency: anything longer is not a turn the phone timed
BURST = 50  # a reconnect flushes up to 50 queued events at once
REFILL = 20.0  # events a second
CAP = 300  # events per phone in CAP_WINDOW; past it the phone is muted until the window ends
CAP_WINDOW = 600.0
MUTED_LINE = "[phone] events muted (over 300 in 10 min)"


@dataclass(frozen=True)
class PhoneEvent:
    event: str
    reason: str = ""
    at_ms: int = 0  # the phone's own clock when it happened
    age_ms: int = 0  # how long it waited on the phone before it was sent
    code: int | None = None  # ws_reconnect: the socket's close code
    offline_s: float | None = None  # ws_reconnect: seconds without a link
    total_ms: int | None = None  # voice_latency: the end of speech to the first word played on the phone
    reply_ms: int | None = None  # voice_latency: the upload until the PC answered (speech recognition included)


def _int(value: object) -> int | None:
    return value if isinstance(value, int) and not isinstance(value, bool) else None


def _number(value: object) -> float | None:
    return float(value) if isinstance(value, (int, float)) and not isinstance(value, bool) else None


def _reason(value: object) -> str:
    if value is None or value == "":
        return ""
    if isinstance(value, str) and (value in REASONS or _FALLBACK.fullmatch(value)):
        return value.strip() or OTHER
    return OTHER


def parse(data: dict) -> PhoneEvent | None:
    """The event in `data`, or None when it isn't one this module knows. Fields outside the list are never read."""
    event = data.get("event")
    at = _int(data.get("at"))
    if not isinstance(event, str) or event not in EVENTS or at is None or not MIN_AT <= at < MAX_AT:
        return None
    age = _int(data.get("age_ms"))
    code = _int(data.get("code"))
    offline = _number(data.get("offline_s"))
    total, reply = _int(data.get("total_ms")), _int(data.get("reply_ms"))
    return PhoneEvent(
        event=event,
        reason=_reason(data.get("reason")),
        at_ms=at,
        age_ms=min(max(age or 0, 0), MAX_AGE_MS),
        code=code if code is not None and 1000 <= code <= 4999 else None,
        offline_s=offline if offline is not None and 0 <= offline <= MAX_OFFLINE_S else None,
        total_ms=total if total is not None and 0 <= total <= MAX_TURN_MS else None,
        reply_ms=reply if reply is not None and 0 <= reply <= MAX_TURN_MS else None,
    )


def line(ev: PhoneEvent) -> str:
    """The log text, with no colons in it: the bug watch keeps a warning only up to its first colon."""
    words = [f"[phone] {EVENTS[ev.event][0]}"]
    if ev.reason:
        words.append(ev.reason)
    if ev.code is not None:
        words.append(f"code {ev.code}")
    if ev.offline_s is not None:
        words.append(f"offline {ev.offline_s:.1f} s")
    if ev.total_ms is not None:
        words.append(f"total {ev.total_ms} ms")
    if ev.reply_ms is not None:
        words.append(f"reply {ev.reply_ms} ms")
    clock = datetime.fromtimestamp(ev.at_ms / 1000).strftime("%H.%M.%S.%f")[:-3]
    queued = f", queued {ev.age_ms / 1000:.1f} s" if ev.age_ms >= 100 else ""
    return f"{' '.join(words)} (phone {clock}{queued})"


def level(ev: PhoneEvent) -> int:
    return EVENTS[ev.event][1]


ALLOW, DROP, MUTE = "allow", "drop", "mute"


@dataclass
class _Bucket:
    tokens: float
    at: float
    window_start: float
    count: int = 0
    muted: bool = False


@dataclass
class Limiter:
    """A token bucket per phone (keyed by its token's hash, so reconnecting doesn't refill it), plus a soft cap so a
    broken page can't fill arvex.log. `allow` says MUTE once when a phone goes over the cap, then DROP."""

    burst: int = BURST
    refill: float = REFILL
    cap: int = CAP
    window: float = CAP_WINDOW
    buckets: dict[str, _Bucket] = field(default_factory=dict)  # one per paired phone (at most MAX_PHONES)

    def allow(self, key: str, now: float) -> str:
        b = self.buckets.get(key)
        if b is None:
            b = self.buckets[key] = _Bucket(tokens=float(self.burst), at=now, window_start=now)
        b.tokens = min(float(self.burst), b.tokens + max(0.0, now - b.at) * self.refill)
        b.at = now
        if now - b.window_start >= self.window:
            b.window_start, b.count, b.muted = now, 0, False
        if b.muted:
            return DROP
        if b.count >= self.cap:
            b.muted = True
            return MUTE
        if b.tokens < 1:
            return DROP
        b.tokens -= 1
        b.count += 1
        return ALLOW

    def clear(self) -> None:
        self.buckets.clear()


def record(data: dict, key: str, now: float, limiter: Limiter) -> bool:
    """Log one phone event if it is well formed and within the limits. True when a line was written."""
    ev = parse(data)
    if ev is None:
        return False
    verdict = limiter.allow(key, now)
    if verdict == MUTE:
        log.warning(MUTED_LINE)
        return True
    if verdict == DROP:
        return False
    log.log(level(ev), line(ev))
    return True
