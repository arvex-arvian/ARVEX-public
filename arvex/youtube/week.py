"""The week's plan for the weekly free Shorts batch (#1113): which Shorts, for which channel, on which day.

Stored in `data/youtube/shorts-weeks/<monday>.json`, next to `shorts-settings.json`. It holds the topic and the
chosen tip with its source for each Short, never a script. A missing or broken file is an empty plan and never
raises. Standard library only, no Claude, no network. The batch itself is `arvex/skills/weekly_shorts.py`.

Weeks start on Monday in Melbourne time (`slots.zone()`); with no time zone data on the PC the clock's own date is
used, as the autopilot's schedule does. Each template can name the channels it suits with a `- **Channels:** nova,
byte` bullet in `docs/earning/style-library.md`; a channel takes two of those, rotating by week, and falls back to
its own default template (`Channel.template`) when none names it. Picking templates and days lives in
`weekpick.py`, the Short folder's manifest and topics in `weekfolder.py` (#1769); both are re-exported here.
"""

from __future__ import annotations

import json
import logging
import os
from dataclasses import dataclass, field
from datetime import date, datetime, timedelta
from pathlib import Path

from . import slots
from .channels import CHANNELS
from .plan import ShortFolder
from .styles import Template
from .weekfolder import (  # noqa: F401  (moved in #1769; re-exported so old imports keep working)
    MANIFEST,
    RECENT_TOPICS,
    post_of,
    recent_topics,
    write_manifest,
)
from .weekpick import (  # noqa: F401  (moved in #1769; re-exported so old imports keep working)
    FRIDAY,
    TUESDAY,
    _channels_of,
    pick_templates,
    post_dates,
)

log = logging.getLogger(__name__)

FOLDER = "shorts-weeks"  # next to the `shorts/` folder
VERSION = 1
PER_CHANNEL = 2  # Shorts a channel gets each week
PLANNED, MADE, SKIPPED, FAILED = "planned", "made", "skipped", "failed"
STATUSES = (PLANNED, MADE, SKIPPED, FAILED)
STAGES = ("script", "rules", "voice", "edit", "time")  # where a Short stopped, for the result line
MAX_TRIES = 2  # runs that may start one Short in a week; each run is already a try and a retry at the script


@dataclass
class Item:
    channel: str  # a channel id from channels.py
    n: int  # 1 or 2: the channel's first or second Short this week
    post_date: str  # ISO date of the day it goes public
    slot: str | None  # Revo's "A" or "B"; None for the others
    template: str  # a style template id
    topic: str = ""
    tip: str = ""
    source: str = ""  # the tip's source URL
    folder: str = ""  # the Short's folder name once it is made
    status: str = PLANNED
    reason: str = ""  # one of STAGES when status is skipped or failed
    tries: int = 0  # runs that started this Short and gave up on it; no new run starts it after MAX_TRIES
    pushed: bool = False  # the "ready" push that names it went out


@dataclass
class WeekPlan:
    week: date
    items: list[Item] = field(default_factory=list)

    def made(self) -> int:
        return sum(1 for i in self.items if i.status == MADE)

    def full(self) -> bool:
        return bool(self.items) and self.made() == len(self.items)


def week_of(now: datetime) -> date:
    """The Monday of `now`'s week. An aware `now` is read in Melbourne time; a naive one is already local."""
    if now.tzinfo is not None:
        try:
            now = now.astimezone(slots.zone())
        except slots.SlotError:
            pass
    day = now.date()
    return day - timedelta(days=day.weekday())


def plan_path(shorts_root: Path, week: date) -> Path:
    return shorts_root.parent / FOLDER / f"{week.isoformat()}.json"


def _item(raw: object) -> Item | None:
    if not isinstance(raw, dict) or not isinstance(raw.get("channel"), str):
        return None
    channel, n, post, template = raw["channel"], raw.get("n"), raw.get("post_date"), raw.get("template")
    if channel not in slots.CHANNEL_NAMES or n not in (1, 2) or not isinstance(template, str):
        return None
    try:
        date.fromisoformat(str(post))
    except ValueError:
        return None
    status = raw.get("status") if raw.get("status") in STATUSES else PLANNED
    text = {k: raw[k] if isinstance(raw.get(k), str) else "" for k in ("topic", "tip", "source", "folder", "reason")}
    tries = raw.get("tries")
    return Item(channel, n, str(post), raw.get("slot") if raw.get("slot") in ("A", "B") else None, template,
                status=status, tries=tries if type(tries) is int and tries > 0 else 0,
                pushed=raw.get("pushed") is True, **text)


def load(shorts_root: Path, week: date) -> WeekPlan:
    """The saved plan for `week`, or an empty one for a missing, unreadable or broken file. Never raises."""
    try:
        data = json.loads(plan_path(shorts_root, week).read_text(encoding="utf-8"))
    except FileNotFoundError:
        return WeekPlan(week)
    except (OSError, ValueError) as exc:
        log.warning("The week's Shorts plan couldn't be read (%s); starting it again", type(exc).__name__)
        return WeekPlan(week)
    raw = data.get("items") if isinstance(data, dict) else None
    items = [i for i in (_item(r) for r in raw) if i is not None] if isinstance(raw, list) else []
    return WeekPlan(week, items)


def save(shorts_root: Path, plan: WeekPlan) -> None:
    """Write the plan atomically. Raises OSError when it can't."""
    path = plan_path(shorts_root, plan.week)
    path.parent.mkdir(parents=True, exist_ok=True)
    data = {"version": VERSION, "week": plan.week.isoformat(), "items": [vars(i) for i in plan.items]}
    tmp = path.with_name(path.name + ".tmp")
    tmp.write_text(json.dumps(data, indent=2), encoding="utf-8")
    os.replace(tmp, path)


def made_count(shorts_root: Path, week: date, channel_id: str) -> int:
    """How many Shorts of `channel_id` this week's plan has made. 0 for no plan."""
    return sum(1 for i in load(shorts_root, week).items if i.channel == channel_id and i.status == MADE)


def new_plan(week: date, library: list[Template]) -> WeekPlan:
    """An empty plan for `week`: two Shorts for each channel, Tuesday's first, with templates and days set."""
    items = []
    for channel in CHANNELS:
        templates = pick_templates(channel, library, week)
        for n, ((day, letter), template) in enumerate(zip(post_dates(channel, week), templates, strict=True), 1):
            items.append(Item(channel.id, n, day.isoformat(), letter, template))
    items.sort(key=lambda i: (i.post_date, [c.id for c in CHANNELS].index(i.channel)))
    return WeekPlan(week, items)


@dataclass(frozen=True)
class Needs:
    waiting: int = 0  # made Shorts Dilshan hasn't approved yet
    failed: int = 0  # Shorts that stopped on the way


def needs_you(shorts_root: Path, week: date) -> dict[str, Needs]:
    """Per channel id, what waits on Dilshan in `week`'s plan and the week before: made Shorts whose review isn't
    approved, and failed ones. Local reads only. Never raises; a broken plan or review counts as not waiting."""
    from .review import Review

    counts: dict[str, list[int]] = {c.id: [0, 0] for c in CHANNELS}
    for monday in (week, week - timedelta(days=7)):
        for item in load(shorts_root, monday).items:
            if item.channel not in counts:
                continue
            if item.status == FAILED:
                counts[item.channel][1] += 1
            elif item.status == MADE:
                try:
                    approved = bool(item.folder) and Review(ShortFolder(shorts_root / item.folder)).approved()
                except Exception:  # a broken review or folder must not fail the round-up
                    log.debug("needs_you: could not read the review in %s", item.folder)
                    approved = False
                if not approved:
                    counts[item.channel][0] += 1
    return {k: Needs(*v) for k, v in counts.items()}
