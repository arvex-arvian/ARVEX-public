"""Bug watch feed: the allowlist for a feed that leaves this PC (#1905).

Used twice: by scripts/bug_watch_push.py before it sends, and by scripts/hq_feed_ingest.py before it writes. A feed
keeps only the laptop name, the beat, a few health numbers, counts, and per problem its time, level, logger and the
code's own message head: only when every word of it (cut at the first colon, bracket or digit) is in a fixed list of
failure words, else just the logger and level travel. Everything else is dropped, so what Dilshan said or ARVEX
replied does not travel even if a log line carried it. Standard library only.
"""

from __future__ import annotations

import re

HOSTS = ("dilshan", "private")
KINDS = ("CRASH", "ERROR", "WARNING", "SLOW", "PHONE", "EVENT", "SELF CUT-OFF", "NO REPLY", "HEARD CHECKS",
         "FACE CLOSED")
EVENTS_MAX = 300
WORDS_MAX = 60
# words a code message head may use; one unknown word and the whole head is left out
_VOCAB = frozenset("""a an and arguments bad broke call cannot can't could couldn't crashed error exception failed
failure for from handler invalid lost missing no not open reply request response retry skill timed timeout tool
fatal python unavailable unexpected unknown update while with write read load save send connect connection""".split())
_HEALTH =("cpu", "ram_free_gb", "ram_total_gb")
_COUNTS = ("wakes", "sleeps", "starts", "typed", "spoken", "corrected", "no")
_LINE = re.compile(r"^(?P<when>\d{4}-\d\d-\d\d [\d:,]+) +(?P<level>[A-Z]+) +(?P<logger>[\w.]+): (?P<msg>.*)$")
_CRASH = re.compile(r"^ARVEX crashed \(run started (?P<when>\d\d \w{3} \d\d:\d\d)\): (?P<msg>.*)$")


def words(text: str) -> str:
    """The code's own first words (up to the first colon, bracket or digit) if all are known failure words, else ''."""
    head = re.split(r"[(:\d]", str(text), maxsplit=1)[0]
    found = re.sub(r"[^A-Za-z' -]+", " ", head).split()
    if not found or any(w.lower() not in _VOCAB for w in found):
        return ""
    return " ".join(found)[:WORDS_MAX]


def clean_line(kind: str, line: object) -> str:
    """The line an event may carry: rebuilt from parts, so no free text comes through."""
    line = line if isinstance(line, str) else ""
    if kind == "CRASH":
        m = _CRASH.match(line)
        return f"ARVEX crashed (run started {m['when']}): {words(m['msg'])}".rstrip(": ") if m else "ARVEX crashed"
    if kind in ("ERROR", "WARNING"):
        m = _LINE.match(line)
        if m:
            return f"{m['when']} {m['level']} {m['logger']}: {words(m['msg'])}".rstrip(": ")[:200]
    return kind  # SLOW, PHONE, ...: the kind and the time are the whole news


def clean_events(events: object) -> list[dict]:
    out = []
    for e in (events if isinstance(events, list) else [])[-EVENTS_MAX:]:
        if not isinstance(e, dict) or e.get("kind") not in KINDS:
            continue
        at = e.get("at")
        if isinstance(at, bool) or not isinstance(at, (int, float)):
            continue
        out.append({"at": at, "kind": e["kind"], "line": clean_line(e["kind"], e.get("line"))})
    return out


def _number(v: object) -> float | int | None:
    return v if isinstance(v, (int, float)) and not isinstance(v, bool) else None


def clean_feed(feed: object, host: str) -> dict:
    """The feed for `host`, allowlisted. Unknown keys and values of the wrong type are dropped."""
    feed = feed if isinstance(feed, dict) else {}
    health_in = feed.get("health") if isinstance(feed.get("health"), dict) else {}
    health: dict = {k: health_in[k] for k in _HEALTH if _number(health_in.get(k)) is not None}
    health["running"] = health_in.get("running") is True
    metrics_in = feed.get("metrics") if isinstance(feed.get("metrics"), dict) else {}
    count_in = metrics_in.get("count") if isinstance(metrics_in.get("count"), dict) else {}
    count = {k: count_in[k] for k in _COUNTS if _number(count_in.get(k)) is not None}
    return {"host": host, "beat": _number(feed.get("beat")), "health": health, "metrics": {"count": count},
            "events": clean_events(feed.get("events"))}
