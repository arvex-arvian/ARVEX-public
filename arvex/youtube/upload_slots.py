"""When an approved Short goes public (#1054, #1113), moved out of `upload.py` (#1766).

A Short for a channel (`channel` in `script.json`) takes that channel's slot in Melbourne time (`slots.py`), one
per channel per day; Revo alternates its slots A and B, one upload at a time. A Short with no channel keeps the old
time (`ARVEX_YOUTUBE_PUBLISH_TIME`, 18:00 local), one per day. A slot only picks the time: nothing goes up before
Dilshan's yes, and never sooner than LEAD_TIME after it. A weekly batch Short (#1113) has its day (Tuesday or
Friday) and Revo's slot letter in `manifest.json`. It keeps that day while it is still LEAD_TIME away and free for
the channel; otherwise it takes the next free Tuesday or Friday. A daily Short (#1850) takes its channel's daily A or
B slot instead (`daily_slots.py`), so two can go public on one day.
"""

from __future__ import annotations

from datetime import date, datetime, time, timedelta, timezone, tzinfo
from pathlib import Path

from . import slots, week
from .daily_slots import daily_publish_at
from .plan import ShortFolder
from .review import approved_shorts, full_video
from .upload_model import DEFAULT_PUBLISH_TIME, LEAD_TIME, UPLOADED, NoTimeZone, Upload, UploadError
from .upload_session import _started
from .upload_text import _known, _records, channel_of, title_and_description


def taken_days(root: Path, channel: str | None = None, tz: tzinfo | None = None) -> set[date]:
    """Days that already have a Short of `channel` going public (None: Shorts with no channel), as dates in `tz`
    (None: local), from `uploaded.jsonl` and from uploads that started and haven't finished. Older lines have no
    channel, so they count as no channel."""
    days: set[date] = set()
    for record in _records(root):
        if _known(record.get("channel")) != channel:
            continue
        try:
            days.add(datetime.fromisoformat(record["publish_at"]).astimezone(tz).date())
        except (ValueError, KeyError, TypeError):
            continue
    for folder in approved_shorts(root):
        started = _started(folder)
        if started is not None and not (folder.path / UPLOADED).exists() and channel_of(folder) == channel:
            days.add(started[1].astimezone(tz).date())
    return days


def last_revo_slot(root: Path) -> str | None:
    """"A" or "B": the slot of the newest Revo upload, or None before the first."""
    for record in reversed(_records(root)):
        if record.get("channel") == slots.REVO and record.get("slot") in ("A", "B"):
            return record["slot"]
    return None


def slot_for(channel: str | None, settings: slots.ShortsSettings, root: Path) -> tuple[time | None, str | None]:
    """(slot time, Revo's "A"/"B" or None) for a channel Short; (None, None) for one with no channel."""
    if channel is None:
        return None, None
    if channel == slots.REVO:
        letter = "B" if last_revo_slot(root) == "A" else "A"
        return settings.slot(f"{slots.REVO}:{letter}"), letter
    return settings.slot(channel), None


def next_slot(now: datetime, taken: set[date], at: time = DEFAULT_PUBLISH_TIME,
              days: tuple[int, ...] | None = None) -> datetime:
    """The first `at` that is at least LEAD_TIME away on a day with no other Short, on one of the weekdays
    `days` (0 = Monday) when given. `now` is aware, in the time zone the slot is in. Compared in UTC, so a
    daylight saving change can't bring the slot under LEAD_TIME."""
    day = now.date()
    for _ in range(366):
        slot = datetime.combine(day, at, tzinfo=now.tzinfo)
        if (slot.astimezone(timezone.utc) - now.astimezone(timezone.utc) >= LEAD_TIME and day not in taken
                and (days is None or day.weekday() in days)):
            return slot
        day += timedelta(days=1)
    raise UploadError("there's no free day in the next year")


def revo_waits(folder: ShortFolder, root: Path) -> bool:
    """True for a Revo Short while another Revo Short's upload has started and not finished."""
    if channel_of(folder) != slots.REVO or _started(folder) is not None:
        return False
    return any(other.path != folder.path and channel_of(other) == slots.REVO and _started(other) is not None
               for other in approved_shorts(root))


def upload_for(folder: ShortFolder, root: Path, now: datetime, at: time = DEFAULT_PUBLISH_TIME) -> Upload:
    """`folder` as an upload, with its title and publish time. Call `ready` first. Raises NoTimeZone when a
    channel Short's Melbourne slot can't be worked out."""
    title, description = title_and_description(folder)
    channel = channel_of(folder)
    started = _started(folder)
    if started:  # a resumed upload keeps its time and slot
        return Upload(folder, title, description, started[1], channel, started[3])
    long_at = full_video(folder)[1]
    if long_at is not None and long_at > now:
        now = long_at  # a cut never goes public before its long video: the slot is at least LEAD_TIME after it (#1115)
    slot_at, letter = slot_for(channel, slots.load(root), root)
    if slot_at is None:
        return Upload(folder, title, description, next_slot(now, taken_days(root), at))
    try:
        tz = slots.zone()
    except slots.SlotError:
        raise NoTimeZone("I can't work out Melbourne time on this PC") from None
    if (daily := daily_publish_at(folder, root, now, tz)) is not None:  # a daily Short's A/B slot (#1850)
        return Upload(folder, title, description, daily[0], channel, daily[1])
    local, taken = now.astimezone(tz), taken_days(root, channel, tz)
    planned = week.post_of(folder.path)  # a weekly batch Short (#1113) has its day, and Revo's letter, planned
    if planned is None:
        return Upload(folder, title, description, next_slot(local, taken, slot_at), channel, letter)
    day, planned_letter = planned
    if channel == slots.REVO and planned_letter:
        slot_at, letter = slots.load(root).slot(f"{slots.REVO}:{planned_letter}"), planned_letter
    wanted = datetime.combine(day, slot_at, tzinfo=tz)
    if wanted.astimezone(timezone.utc) - now.astimezone(timezone.utc) >= LEAD_TIME and day not in taken:
        publish_at = wanted
    else:  # approved too late, or the day is taken: the next free Tuesday or Friday
        publish_at = next_slot(local, taken, slot_at, (week.TUESDAY, week.FRIDAY))
    return Upload(folder, title, description, publish_at, channel, letter)
