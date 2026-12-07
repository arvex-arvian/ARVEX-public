"""How a phone action's day, clock time and timer length are said back (#9, #17), split from phone_actions.py
(#1734). `arvex.phone_actions` re-exports every name here.
"""

from __future__ import annotations

from datetime import datetime, timedelta


def spoken_duration(seconds: int) -> str:
    """"8 minutes", "1 hour 30 minutes", "1 minute 5 seconds": a timer's length, said back."""
    hours, rest = divmod(seconds, 3600)
    minutes, secs = divmod(rest, 60)
    return " ".join(f"{n} {unit}{'' if n == 1 else 's'}"
                    for n, unit in ((hours, "hour"), (minutes, "minute"), (secs, "second")) if n)


def _ordinal(n: int) -> str:
    return f"{n}{'th' if 10 <= n % 100 <= 20 else {1: 'st', 2: 'nd', 3: 'rd'}.get(n % 10, 'th')}"


def spoken_day(day: datetime, now: datetime) -> str:
    """"today", "tomorrow", else "Friday the 13th", plus " of December" when it isn't this month. Never the year."""
    if day.date() == now.date():
        return "today"
    if day.date() == (now + timedelta(days=1)).date():
        return "tomorrow"
    said = f"{day:%A} the {_ordinal(day.day)}"
    return said if (day.year, day.month) == (now.year, now.month) else f"{said} of {day:%B}"


def spoken_clock(at: datetime) -> str:
    """"1 pm", "1:30 pm", "noon", "midnight": always am or pm, so a booking can't be misheard."""
    if at.minute == 0 and at.hour in (0, 12):
        return "midnight" if at.hour == 0 else "noon"
    minutes = f":{at.minute:02d}" if at.minute else ""
    return f"{at.hour % 12 or 12}{minutes} {'am' if at.hour < 12 else 'pm'}"
