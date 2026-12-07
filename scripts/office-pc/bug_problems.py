"""Which watcher events are worth a ticket, and the ticket text (#1506), moved out of auto_bug_tickets.py (#1778).

auto_bug_tickets.py re-exports every name here.
"""
from __future__ import annotations

import re
import time

HOUR = 3600
DAY = 24 * HOUR
FEED_STALE = 30 * 60
WINDOW = {"crash": DAY, "feed": DAY}  # everything else: the last hour
THRESHOLD = {"crash": 1, "voice": 1, "slow": 10, "feed": 1}  # everything else (a repeated error): 3
ERROR_REPEATS = 3
_LINE = re.compile(r"^(?:[A-Z ]+: )?\d{4}-\d\d-\d\d [\d:,]+ +(?P<level>[A-Z]+) +(?P<logger>[\w.]+): (?P<msg>.*)$")


def key_of(event: dict) -> tuple[str, str] | None:
    """(key, short title) for an event worth a ticket, or None."""
    kind = event.get("kind", "")
    m = _LINE.match(event.get("line", ""))
    logger = m.group("logger") if m else "arvex"
    msg = m.group("msg") if m else ""
    if kind == "CRASH":
        return "crash", "ARVEX crashed"
    if "Text-to-speech failed again" in msg:
        return "voice", "ARVEX's voice keeps failing"
    if kind == "ERROR":
        # the title is read by office agents without a person first: letters only, from before any (, : or digit
        words = re.split(r"[(:\d]", msg, maxsplit=1)[0]
        words = " ".join(re.sub(r"[^A-Za-z' -]+", " ", words).split())[:60].strip()
        return f"error:{logger}:{words}", f"Error in {logger}: {words}" if words else f"Error in {logger}"
    if kind == "SLOW":
        return "slow", "ARVEX answers are slow"
    return None


def problems(events: list[dict], now: float, beat: float | None = None) -> dict[str, dict]:
    """Problems over their threshold: key -> {title, times}. `beat` is when the feed was last written."""
    found: dict[str, dict] = {}
    for e in events:
        k = key_of(e)
        if not k:
            continue
        key, title = k
        at = e.get("at")
        if not isinstance(at, (int, float)) or now - at > WINDOW.get(key, HOUR):  # a bad time can't stop the run
            continue
        found.setdefault(key, {"title": title, "times": []})["times"].append(at)
    if beat is not None and now - beat > FEED_STALE:
        found["feed"] = {"title": "the bug watcher feed stopped updating", "times": [beat]}
    return {k: p for k, p in found.items() if len(p["times"]) >= THRESHOLD.get(k, ERROR_REPEATS)}


def body_of(key: str, p: dict) -> str:
    def t(s: float) -> str:
        return time.strftime("%d %b %H:%M", time.localtime(s))
    if key == "feed":
        seen = (f"HQ WATCH's events.json was last written {t(p['times'][0])}, so the watcher sees nothing new. "
                "Check that `scripts/bug_watch_feed.py --loop` is running on the office PC.")
    else:
        span = "last day" if key in WINDOW else "last hour"
        seen = (f"Seen {len(p['times'])} time(s) in the {span}, first {t(min(p['times']))}, "
                f"last {t(max(p['times']))}. Details are in `logs/arvex.log` and on HQ WATCH; "
                "no spoken words are copied here.")
    return (f"Filed by the bug watcher (#1506). {seen}\n\n"
            "Done when the cause is fixed, a test covers it, and it doesn't come back for a day.")
