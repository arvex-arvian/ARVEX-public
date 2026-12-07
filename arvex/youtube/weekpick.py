"""Which templates and which days a channel's weekly Shorts get (#1113).

Moved out of `week.py` (#1769), which re-exports every name here so `from arvex.youtube.week import X` keeps
working. Each template can name the channels it suits with a `- **Channels:** nova, byte` bullet in
`docs/earning/style-library.md`.
"""

from __future__ import annotations

import re
from datetime import date, timedelta

from .channels import Channel
from .styles import Template

TUESDAY, FRIDAY = 1, 4  # the posting days, as weekday numbers


def _channels_of(template: Template) -> set[str]:
    return set(re.findall(r"[a-z]+", template.fields.get("channels", "").lower()))


def pick_templates(channel: Channel, library: list[Template], week: date) -> tuple[str, str]:
    """The ids of the channel's two Shorts this week. Templates whose `Channels` bullet names the channel, two
    different ones rotating by ISO week number (the same one twice when only one names it); the channel's own
    default template when none does. An empty or broken library is not an error."""
    suited = sorted((t.id for t in library if channel.id in _channels_of(t)), key=lambda i: int(i[1:]))
    if not suited:
        return channel.template, channel.template
    start = week.isocalendar().week
    return suited[start % len(suited)], suited[(start + 1) % len(suited)]


def post_dates(channel: Channel, week: date) -> list[tuple[date, str | None]]:
    """Tuesday and Friday of `week`; Revo's are slot A and slot B."""
    letters: tuple[str | None, str | None] = ("A", "B") if channel.ab_slots else (None, None)
    return [(week + timedelta(days=TUESDAY), letters[0]), (week + timedelta(days=FRIDAY), letters[1])]
