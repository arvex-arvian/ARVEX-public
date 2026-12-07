"""When an approved daily Short goes public (#1850): the daily channel's two slots, A and B, every day.

A daily Short has the `daily.json` marker (`autopilot/daily_state.py`). It takes the earliest (day, letter), A then
B, that is at least LEAD_TIME away and not yet taken for its channel, in Melbourne time. Taken comes from
`uploaded.jsonl` (its `slot` field) and from uploads that started and haven't finished; an older record or upload of
that channel with no letter counts as A. So two Shorts approved in the morning go up on A and B of the same day, and
later ones roll over (B today while it is free, then A tomorrow). The times are the channel's `<id>:A` and `<id>:B`
slots (`slots.py`), which "move Nova B to 8 PM" changes. Any other Short gets None and keeps its usual slot.

A slot only picks the time: nothing goes up before Dilshan's yes, and uploads stay private with a publish time.
"""

from __future__ import annotations

from datetime import date, datetime, timedelta, timezone, tzinfo
from pathlib import Path

from . import slots
from .plan import ShortFolder
from .review import approved_shorts
from .upload_model import LEAD_TIME, UPLOADED, UploadError
from .upload_session import _started
from .upload_text import _records, channel_of

LETTERS = ("A", "B")


def is_daily(folder: ShortFolder) -> bool:
    """True for a Short the daily mode made (it has the `daily.json` marker)."""
    from ..autopilot import daily_state  # here, not at the top: the autopilot package imports the upload modules

    return daily_state.marker(folder.path) is not None


def taken_slots(root: Path, channel: str, tz: tzinfo) -> set[tuple[date, str]]:
    """(day in `tz`, "A"/"B") of `channel`'s Shorts going public, from `uploaded.jsonl` and started uploads."""
    taken: set[tuple[date, str]] = set()
    for record in _records(root):
        if record.get("channel") != channel:
            continue
        try:
            day = datetime.fromisoformat(record["publish_at"]).astimezone(tz).date()
        except (ValueError, KeyError, TypeError):
            continue
        taken.add((day, record["slot"] if record.get("slot") in LETTERS else "A"))
    for folder in approved_shorts(root):
        started = _started(folder)
        if started is not None and not (folder.path / UPLOADED).exists() and channel_of(folder) == channel:
            taken.add((started[1].astimezone(tz).date(), started[3] or "A"))
    return taken


def daily_publish_at(folder: ShortFolder, root: Path, now: datetime, tz: tzinfo) -> tuple[datetime, str] | None:
    """(publish time, "A" or "B") for a daily Short of a channel ARVEX runs; None for any other Short. Compared in
    UTC, so a daylight saving change can't bring the slot under LEAD_TIME."""
    channel = channel_of(folder)
    if channel is None or not is_daily(folder):
        return None
    settings, taken = slots.load(root), taken_slots(root, channel, tz)
    times = {letter: settings.slot(f"{channel}:{letter}") for letter in LETTERS}
    day, now_utc = now.astimezone(tz).date(), now.astimezone(timezone.utc)
    for _ in range(366):
        for letter in sorted(LETTERS, key=lambda x: times[x]):  # earliest first, if B was moved before A
            at = datetime.combine(day, times[letter], tzinfo=tz)
            if at.astimezone(timezone.utc) - now_utc >= LEAD_TIME and (day, letter) not in taken:
                return at, letter
        day += timedelta(days=1)
    raise UploadError("there's no free day in the next year")
