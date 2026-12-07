"""The ETA words the office really writes, beyond ISO dates and "N days" (#1233: TICKETS showed "no ETA yet" for most
tickets). `office_dashboard_base.parse_eta` tries these on labelled ETA lines only, after its own two rules found
nothing on any line:

- a day and month with no year: "6 Nov", "Fri 27 Nov", "25 November" (the year is the ticket's, or the next one when
  that date would be more than six months before the ticket was opened),
- "today", "tomorrow", "tonight",
- "half a day", "a day", "an hour", "a week".

A date means the end of that day in Melbourne, as for an ISO date.
"""

from __future__ import annotations

import re
from datetime import datetime, timedelta, timezone
from zoneinfo import ZoneInfo

MELBOURNE = ZoneInfo("Australia/Melbourne")
MONTHS = {m: i for i, m in enumerate(("jan", "feb", "mar", "apr", "may", "jun", "jul", "aug", "sep", "oct", "nov",
                                      "dec"), start=1)}
_DAY_MONTH = re.compile(r"\b(\d{1,2})\s+(jan(?:uary)?|feb(?:ruary)?|mar(?:ch)?|apr(?:il)?|may|june?|july?|aug(?:ust)?|"
                        r"sep(?:t(?:ember)?)?|oct(?:ober)?|nov(?:ember)?|dec(?:ember)?)\b", re.I)  # not "3 decisions"
_WORDS = {"half a day": timedelta(hours=12), "a day": timedelta(days=1), "an hour": timedelta(hours=1),
          "a week": timedelta(days=7)}


def _end_of(day: datetime) -> datetime:
    return day.replace(hour=23, minute=59, second=0, microsecond=0).astimezone(timezone.utc)


def more_eta(text: str, created: datetime) -> datetime | None:
    """The date `text` means by the extra rules, or None."""
    low = text.lower()
    local = created.astimezone(MELBOURNE)
    if found := _DAY_MONTH.search(low):
        day, month = int(found.group(1)), MONTHS[found.group(2)[:3]]
        for year in (local.year, local.year + 1):
            try:
                when = datetime(year, month, day, tzinfo=MELBOURNE)
            except ValueError:
                continue  # 31 Nov: no such day; 29 Feb: maybe next year
            if when >= local - timedelta(days=183):
                return _end_of(when)
        return None
    for word, extra in (("tomorrow", 1), ("today", 0), ("tonight", 0)):
        if re.search(rf"\b{word}\b", low):
            return _end_of(local + timedelta(days=extra))
    for words, span in _WORDS.items():
        if re.search(rf"\b{words}\b", low):
            return created + span
    return None
