"""Promise guard (#1501, #1508): a promised time that passes with nothing delivered reaches Dilshan, even when every
Claude session is down.

Plain script, no Claude, run by the Delivery Lead every 10 minutes. A thread that gives Dilshan a time writes on the
ticket: `Promised: <what> by <time>`, for example "Promised: the watcher loop live by 9:00am Wed 11 Nov". When the
work is done it writes a line starting `Delivered: <what>`. This check reads comments on open tickets touched in the
last 3 days. A promise whose time has passed, with no `Delivered:` line for it after it, gets one push to Dilshan and a
comment on the ticket. Times are Melbourne time, read as written.

Only office accounts count: a `Promised:` line from anyone else would put their text on Dilshan's phone. A line with
an impossible date ("31 Nov", "9:75am") is skipped, never fatal, so one typo can't switch the guard off.
"""
from __future__ import annotations

import os
import re
import sys
import time
from collections.abc import Callable, Iterable
from datetime import datetime

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import office_bots  # noqa: E402  (who the office is, on GitHub and on Gitea)

# The guard talks only to our own Gitea, where these names can't be registered by anyone else.
AUTHORS = office_bots.GITEA_BOTS | {"office-bot"}
MAX_PUSHES = 3  # per run; any more go out as one summary push
PAGE = 50
MAX_PAGES = 20  # stop even if the server ignores `page`
KEEP = 7 * 86400  # how long a told promise is remembered
HALF_YEAR = 182 * 86400

_PROMISE = re.compile(r"Promised:\s*(?P<what>.+?)\s+by\s+(?P<h>\d{1,2})(?::(?P<m>\d\d))?\s*(?P<ap>am|pm)\b[^\d\n]*?"
                      r"(?P<d>\d{1,2})\s+(?P<mon>Jan|Feb|Mar|Apr|May|Jun|Jul|Aug|Sep|Oct|Nov|Dec)", re.I)
_DELIVERED = re.compile(r"^\s*Delivered:\s*(?P<what>.*)$", re.I | re.M)
_MONTHS = {m: i for i, m in enumerate(
    ("jan", "feb", "mar", "apr", "may", "jun", "jul", "aug", "sep", "oct", "nov", "dec"), 1)}


def _due(m: re.Match[str], now: float) -> float | None:
    """The promised time, in the year that puts it nearest `now` (a 31 Dec promise for "1 Jan" is next year)."""
    h, minute = int(m["h"]), int(m["m"] or 0)
    if not 1 <= h <= 12:
        return None
    h = h % 12 + (12 if m["ap"].lower() == "pm" else 0)
    year, mon, day = time.localtime(now).tm_year, _MONTHS[m["mon"].lower()], int(m["d"])
    try:
        due = datetime(year, mon, day, h, minute).timestamp()
        if abs(due - now) > HALF_YEAR:
            due = datetime(year + (1 if due < now else -1), mon, day, h, minute).timestamp()
    except ValueError:  # 31 Nov, 9:75am, 29 Feb in the wrong year
        return None
    return due


def _lines(text: str, now: float) -> list[tuple[int, str, float | None]]:
    """(position, what, due) for each readable `Promised:` line and each `Delivered:` line (due None), in text order."""
    out: list[tuple[int, str, float | None]] = [(m.start(), m["what"], None) for m in _DELIVERED.finditer(text)]
    for m in _PROMISE.finditer(text):
        due = _due(m, now)
        if due is not None:
            out.append((m.start(), m["what"].strip()[:120], due))
    return sorted(out, key=lambda line: line[0])


def promises_in(text: str, now: float) -> list[tuple[str, float]]:
    """(what, due) for every readable `Promised:` line in one comment."""
    return [(what, due) for _, what, due in _lines(text, now) if due is not None]


def _words(text: str) -> set[str]:
    return {w for w in re.findall(r"[a-z0-9]+", text.lower()) if len(w) > 2}


def _by_office(c: dict, authors: Iterable[str]) -> bool:
    return (c.get("user") or {}).get("login") in authors


def overdue(comments: list[dict], now: float, authors: Iterable[str] = AUTHORS) -> list[tuple[str, float]]:
    """(what, due) for each promise past its time, by less than KEEP, with no later Delivered: line for it.

    Each `Delivered:` line clears one earlier open promise: the one sharing most words with it, the oldest on a tie.
    Older misses are left out: their told keys have expired, so a new comment on the ticket would push them again.
    """
    authors = frozenset(authors)
    open_: list[tuple[str, float]] = []
    for c in comments:
        if not _by_office(c, authors):
            continue
        for _, what, due in _lines(c.get("body") or "", now):
            if due is not None:
                open_.append((what, due))
            elif open_:
                said = _words(what)
                shared = [len(said & _words(w)) for w, _ in open_]
                open_.pop(shared.index(max(shared)))  # index() gives the oldest on a tie
    return [p for p in open_ if now - KEEP < p[1] <= now]


def _all(call: Callable, path: str) -> list[dict]:
    """Every item of a Gitea list, page by page (it returns at most `limit` per call, oldest comment first)."""
    out: list[dict] = []
    sep = "&" if "?" in path else "?"
    for page in range(1, MAX_PAGES + 1):
        got = call("GET", f"{path}{sep}limit={PAGE}&page={page}") or []
        out.extend(got)
        if len(got) < PAGE:
            break
    return out


def _when(due: float) -> str:
    when = time.strftime("%I:%M%p %a %d %b", time.localtime(due)).lstrip("0")
    return when.replace("AM", "am").replace("PM", "pm")


def check(call, push, log, state: dict, now: float | None = None, authors: Iterable[str] = AUTHORS) -> list[str]:
    now = time.time() if now is None else now
    told = state.setdefault("promises_told", {})
    for key in [k for k, at in told.items() if at < now - KEEP]:
        del told[key]
    since = time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime(now - 3 * 86400))  # no "+" in a URL query
    missed: list[tuple[str, int, str, float]] = []
    for issue in _all(call, f"/issues?state=open&type=issues&since={since}"):
        n = issue["number"]
        try:
            comments = _all(call, f"/issues/{n}/comments")
        except Exception as exc:  # noqa: BLE001 - one ticket that can't be read must not hide the others
            log(f"PROMISE GUARD #{n} comments unreadable: {exc}")
            continue
        missed += [(f"{n}:{int(due)}", n, what, due) for what, due in overdue(comments, now, authors)
                   if f"{n}:{int(due)}" not in told]
    sent = []
    for key, n, what, due in missed[:MAX_PUSHES]:
        try:
            push("ARVEX promise missed",
                 f"Ticket {n}: '{what}' was promised by {_when(due)} and isn't marked delivered.")
        except Exception as exc:  # noqa: BLE001 - not told yet, so the next run tries again
            log(f"PROMISE GUARD #{n} push failed: {exc}")
            continue
        told[key] = now
        sent.append(key)
        log(f"PROMISE GUARD #{n} overdue: {what}")
        safe = what.replace("`", "'")  # in code quotes, so an @name or link in it isn't rendered by Gitea
        note = (f"Promise check (#1508): `{safe}` was due {_when(due)} and isn't marked delivered. "
                "Dilshan has been told.")
        try:
            call("POST", f"/issues/{n}/comments", {"body": note})
        except Exception as exc:  # noqa: BLE001 - Dilshan has the push; the note is only a record
            log(f"PROMISE GUARD #{n} note failed: {exc}")
    rest = missed[MAX_PUSHES:]
    if rest:
        tickets = ", ".join(sorted({f"#{n}" for _, n, _, _ in rest}))
        try:
            push("ARVEX promises missed", f"{len(rest)} more missed promises, on tickets {tickets}.")
        except Exception as exc:  # noqa: BLE001
            log(f"PROMISE GUARD summary push failed: {exc}")
        else:
            for key, *_ in rest:
                told[key] = now
                sent.append(key)
    return sent
