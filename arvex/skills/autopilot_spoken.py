"""How the autopilot skill words things aloud: times, paused jobs, last results (#1745: moved out of autopilot.py)."""

from __future__ import annotations

import re
from datetime import datetime

from ..autopilot.oks import BY_HAND, OkItem
from ..autopilot.routine import NOT_BUILT_LINE, Routine, RoutineJob
from .autopilot_phrases import _FILLER


def platform_key(heard: str) -> str:
    """"red bubble" -> "redbubble", "legit" -> "legiit", "freelancer dot com" -> "freelancer"."""
    word = heard.replace(" dot com", "").replace(" com", "").replace(" ", "")
    return {"legit": "legiit", "tpublic": "teepublic"}.get(word, word)


def _plain(text: str) -> str:
    t = text.lower().replace("'", "").replace("’", "")
    t = re.sub(r"[^\w\s]", " ", t)
    t = " ".join(_FILLER.sub(" ", t).split())
    t = re.sub(r"\bauto pilot\b", "autopilot", t)
    return re.sub(r"\bthe autopilot\b", "autopilot", t)


def spoken_clock(at: datetime) -> str:
    """"7 AM", "2:30 PM", "noon", "midnight"."""
    if at.minute == 0 and at.hour in (0, 12):
        return "midnight" if at.hour == 0 else "noon"
    hour = at.hour % 12 or 12
    minutes = f":{at.minute:02d}" if at.minute else ""
    return f"{hour}{minutes} {'AM' if at.hour < 12 else 'PM'}"


def spoken_when(at: datetime, now: datetime) -> str:
    """"right away", "at 7 AM", "tomorrow at 7 AM", "on Friday at 7 AM"."""
    if at <= now:
        return "right away"
    days = (at.date() - now.date()).days
    if days == 0:
        return "at " + spoken_clock(at)
    if days == 1:
        return "tomorrow at " + spoken_clock(at)
    return f"on {at.strftime('%A')} at {spoken_clock(at)}"


def _capital(text: str) -> str:
    return text[:1].upper() + text[1:]


def _yes_words(item: OkItem) -> str:
    """The exact yes for an item: "yes, send it", or "yes, do it" for one done by hand."""
    return "yes, do it" if item.kind in BY_HAND else f"yes, {item.kind} it"


def paused_line(jobs: list[RoutineJob]) -> str:
    if not jobs:
        return ""
    if len(jobs) == 1:
        return f" {_capital(jobs[0].spoken)} is paused after three failures."
    if len(jobs) == 2:
        return f" {_capital(jobs[0].spoken)} and {jobs[1].spoken} are paused."
    return f" {len(jobs)} jobs are paused."


def results_line(routine: Routine) -> str:
    """" Last results: the email check, 2 reply drafts; the sales check, no new sales." """
    found = routine.last_results()
    if not found:
        return ""
    # the reason after "not built yet" is for the log; aloud it would repeat on every answer
    said = [(job, NOT_BUILT_LINE if line.startswith(NOT_BUILT_LINE) else line.rstrip(".")) for job, line in found]
    return " Last results: " + "; ".join(f"{job.spoken}, {line}" for job, line in said) + "."


def unpaused_line(jobs: list[RoutineJob]) -> str:
    if not jobs:
        return ""
    if len(jobs) == 1:
        return f" I've un-paused {jobs[0].spoken}."
    return f" I've un-paused {len(jobs)} jobs."
