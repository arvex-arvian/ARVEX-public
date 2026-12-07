"""The needs-info sweep's log, `data/office_needs_info_sweep.log` (#2373): how its lines look and what they add up to.

The sweep (scripts/office_needs_info_sweep.py, run by the hourly queue top-up) writes one line before it changes a
ticket's labels, and one `FAILED` line when the change didn't go through:

    2026-12-04T10:00:00Z requeuing #812 Title      back to the queue for a product-manager re-spec
    2026-12-04T10:00:01Z waiting #640 Title        re-specced once already: now waiting on Dilshan
    2026-12-04T10:00:02Z FAILED #640 (HTTP 403)

one `BUILT` line, at most once a day, for a parked ticket the PM called built (it only waits for a live check):

    2026-12-04T10:00:00Z BUILT #2373 Title

and, each run it is switched on, one line with the ready tickets it found and the target it fills up to:

    2026-12-04T10:00:00Z ready 12 of 40

The office status skill reads it for "how many needs-info tickets moved today?" and "how many tickets wait for a live
check?", and the sweep reads which tickets it already sent back once. Numbers and times only are ever spoken; titles
are cleaned to one plain line.
"""

from __future__ import annotations

import re
from datetime import date, datetime, tzinfo

LOG_FILE = "office_needs_info_sweep.log"
REQUEUED, WAITING, FAILED, BUILT = "requeuing", "waiting", "FAILED", "BUILT"
TITLE_CHARS = 120
SAY_NUMBERS = 10  # ticket numbers read out for "how many wait for a live check?"; the rest are "and N more"
_LINE = re.compile(r"^(\S+) (requeuing|waiting|FAILED|BUILT) #(\d{1,6})\b")
_READY = re.compile(r"^(\S+) ready (\d{1,6}) of (\d{1,6})$")


def clean(title: str) -> str:
    """One line of plain text, so a title can't write a false line into the log."""
    return "".join(c for c in " ".join(title.split()) if c.isprintable())[:TITLE_CHARS]


def log_line(stamp: str, kind: str, number: int, rest: str = "") -> str:
    return f"{stamp} {kind} #{number} {clean(rest)}".rstrip()


def ready_line(stamp: str, ready: int, target: int) -> str:
    return f"{stamp} ready {ready} of {target}"


def _when(stamp: str) -> datetime | None:
    try:
        when = datetime.fromisoformat(stamp.replace("Z", "+00:00"))
    except ValueError:
        return None
    return when if when.tzinfo is not None else None


def ready_on(text: str, day: date, tz: tzinfo | None) -> tuple[int, int] | None:
    """(ready, target) from the last ready line on `day` in time zone `tz`, or None when the sweep wrote none."""
    last = None
    for line in text.splitlines():
        if (m := _READY.match(line)) and (when := _when(m.group(1))) and when.astimezone(tz).date() == day:
            last = int(m.group(2)), int(m.group(3))
    return last


def _events(text: str) -> list[tuple[datetime, str, int]]:
    """The lines that worked, oldest first: a FAILED line takes back the last line before it for that ticket. Lines
    that don't parse (a cut-off write, someone's edit) are skipped."""
    done: list[tuple[datetime, str, int]] = []
    for line in text.splitlines():
        m = _LINE.match(line)
        if not m:
            continue
        when = _when(m.group(1))
        if when is None:
            continue
        number = int(m.group(3))
        if m.group(2) == FAILED:
            last = next((i for i in range(len(done) - 1, -1, -1) if done[i][2] == number), None)
            if last is not None:
                del done[last]
            continue
        done.append((when, m.group(2), number))
    return done


def swept_numbers(text: str) -> set[int]:
    """Tickets the sweep already sent back to the PM once. A second `needs-info` on one of them is a real question for
    Dilshan, so it goes to `waiting-on-dilshan` instead of round again."""
    return {n for _, kind, n in _events(text) if kind == REQUEUED}


def moved_on(text: str, day: date, tz: tzinfo | None) -> tuple[int, int]:
    """(sent back to the queue, moved to waiting on Dilshan) on `day` in time zone `tz`."""
    today = [kind for when, kind, _ in _events(text) if when.astimezone(tz).date() == day]
    return today.count(REQUEUED), today.count(WAITING)


def built_on(text: str, day: date, tz: tzinfo | None) -> list[int]:
    """Tickets with a `BUILT` line on `day` in time zone `tz`, lowest first, each once."""
    return sorted({n for when, kind, n in _events(text) if kind == BUILT and when.astimezone(tz).date() == day})


def live_line(text: str | None, now: datetime) -> str:
    """The spoken answer to "how many tickets wait for a live check?": today's `BUILT` tickets. It says only what the
    log knows: the sweep reads just the tickets it picks, and none while the ready target is met, so "none met" is not
    "none parked". None: the log couldn't be read."""
    if text is None:
        return "I couldn't read the needs-info sweep's log."
    found = built_on(text, now.date(), now.tzinfo)
    if found:
        said = ", ".join(str(n) for n in found[:SAY_NUMBERS])
        more = f", and {len(found) - SAY_NUMBERS} more" if len(found) > SAY_NUMBERS else ""
        tickets = "1 built ticket" if len(found) == 1 else f"{len(found)} built tickets"
        return f"Today's needs-info sweep met {tickets} waiting for a live check: {said}{more}."
    ready = ready_on(text, now.date(), now.tzinfo)
    if ready is None:
        return "The needs-info sweep hasn't run today, so I don't know which tickets wait for a live check."
    none = "The needs-info sweep met no built tickets today. It only reads the tickets it picks"
    if ready[0] >= ready[1]:
        return f"{none}, and none once the target is met: {ready[0]} ready of target {ready[1]}."
    return f"{none}."


def moved_line(text: str | None, now: datetime) -> str:
    """The spoken answer to "how many needs-info tickets moved today?", with today's last "N ready of target T" when
    the sweep wrote one. None: the log couldn't be read."""
    if text is None:
        return "I couldn't read the needs-info sweep's log."
    queued, waiting = moved_on(text, now.date(), now.tzinfo)
    target = ready_on(text, now.date(), now.tzinfo)
    last = f" {target[0]} ready of target {target[1]}." if target else ""
    if not queued and not waiting:
        return f"No needs-info tickets moved today.{last}"
    back = f"{queued} needs-info ticket{'s' if queued != 1 else ''} went back to the queue for a re-spec today"
    if not waiting:
        return f"{back}.{last}"
    return f"{back}, and {waiting} now wait{'s' if waiting == 1 else ''} on you.{last}"
