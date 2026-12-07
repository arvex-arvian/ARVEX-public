"""What `freelance` says and the words it answers to, and its small pure helpers (#855, #857, #1076, #1082)."""

from __future__ import annotations

import datetime as dt
import re
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from arvex.freelance.bids import DAILY_CAP, service_named
from arvex.freelance.gigs import HOURLY_MARK, WORTH_A_LOOK, Score

from .shop import NO_MAIL

_FILLER = re.compile(r"\b(?:hey|arvex|arvix|arvis|please|can you|could you|tell me|now)\b")
_ASK = re.compile(
    r"(?:what|which) (?:freelance )?services (?:do we|do you|can we|can you) (?:offer|sell|provide)"
    r"(?: for freelance)?"
    r"|what (?:do we|do you) offer(?: for freelance(?: work)?)?"
    r"|what are our (?:freelance )?services"
)
_NEW_GIGS = re.compile(r"(?:any|are there any) (?:new |good )?(?:gigs|freelance jobs)(?: today)?"
                       r"|what gigs (?:came in|are there)(?: today)?|(?:read me |what are )?(?:the )?best gigs"
                       r"|(?:read me|tell me about) the (?:new )?gigs")
_COPIED = re.compile(r"(?:check|score|rate) the (?:gig|job) (?:i copied|on (?:the|my) clipboard)")
_PASTED = re.compile(r"^\s*(?:hey\s+)?(?:arvex[,\s]+)?(?:check|score|rate) this (?:gig|job)\s*[:\-–]\s*(.+)$",
                     re.I | re.S)
_PPH = r"(?:peopleperhour|people per hour|pph|p p h)"
_PPH_MESSAGES = re.compile(
    rf"(?:(?:do i have|have i got|are there) )?any (?:new |unread )?(?:{_PPH} messages|messages (?:on|from) {_PPH})"
    rf"|how many (?:new |unread )?{_PPH} messages(?: do i have| are there)?"
    rf"|check (?:my |the )?{_PPH} messages")
_DRAFT = re.compile(r"(?:draft|write) (?:me )?an? (?:freelancer )?bid for (?:the|my) (?:top|best) gig"
                    r"(?: on freelancer)?")
_LEFT = re.compile(r"how many (?:freelancer )?bids (?:are |do i have )?(?:left|remaining)(?: today)?"
                   r"|how many (?:freelancer )?bids can i (?:do|draft|make)(?: today)?")
_SUBMIT = re.compile(r"(?:submit|send|post) (?:the|my) (?:freelancer )?bid")
MIN_GIG_WORDS = 5
TIMEZONE = "Australia/Melbourne"  # the bid count resets at midnight here

NO_GIGS = "No gigs worth a look in the last day."
NO_CLIPBOARD = "There's no text on the clipboard to check."
TOO_SHORT = "That's too short to judge. Paste the whole gig after 'check this gig'."
# PeoplePerHour message lines (#1076): the site and a count only, never a name, subject, text, link or time.
SAID_PPH_ONE = "You have a new PeoplePerHour message."
SAID_PPH_MANY = "You have {n} new PeoplePerHour messages."
SAID_PPH_NONE = "No new PeoplePerHour messages."
SAID_PPH_COUNT_ONE = "One new PeoplePerHour message."
SAID_PPH_COUNT = "{n} new PeoplePerHour messages."
SAID_PPH_NO_MAIL = NO_MAIL


def pph_alert(n: int) -> str:
    """The alert after a mail check that found `n` (1 or more) new PeoplePerHour messages: one line."""
    return SAID_PPH_ONE if n == 1 else SAID_PPH_MANY.format(n=n)


def pph_count(n: int) -> str:
    """The answer to "any PeoplePerHour messages?"."""
    if n == 0:
        return SAID_PPH_NONE
    return SAID_PPH_COUNT_ONE if n == 1 else SAID_PPH_COUNT.format(n=n)


HOURLY = "That one's hourly, and I only bid fixed price on Freelancer."
LOW_SCORE = "That one only scores {points}, so I won't draft a bid for it."
NO_FREELANCER = "No Freelancer gigs worth a bid in the last day."
ONLY_CONTESTS = "Today's Freelancer gigs are all contests, and I don't draft contest entries yet."
CAP_REACHED = f"That's {DAILY_CAP} bids today, the most I'll draft. The count resets at midnight."
NO_COPY = "I wrote the bid but couldn't put it on the clipboard. Try again in a moment."
DRAFTED = "Bid for {title} at {price} dollars, {days} days."
ON_CLIPBOARD = " It's on your clipboard. {left} left today."
LAST_ONE = " It's on your clipboard, and that's the last one for today."
NOT_SAVED = " It's on your clipboard, but I couldn't save today's count."
LEFT = "{left} of " + str(DAILY_CAP) + " left today."
NONE_LEFT = "None left today. The count resets at midnight."
ALL_LEFT = f"All {DAILY_CAP} left today."
SUBMIT_IS_YOURS = "I only put bids on your clipboard, sir. Pressing Submit on Freelancer is yours."


def _plain(text: str) -> str:
    t = re.sub(r"[^\w\s]", " ", text.lower())
    return " ".join(_FILLER.sub(" ", t).split())


def melbourne_day(now: dt.datetime) -> str:
    """The Melbourne calendar date of `now` (naive times are this PC's local time), as YYYY-MM-DD."""
    local = now if now.tzinfo is not None else now.astimezone()
    try:
        zone = ZoneInfo(TIMEZONE)
    except (ZoneInfoNotFoundError, ValueError, OSError):  # no time zone data: the PC is in Melbourne anyway
        return local.date().isoformat()
    return local.astimezone(zone).date().isoformat()


def bid_refusal(gig: dict, result: dict) -> str | None:
    """Why ARVEX won't draft a bid for this gig, in one spoken line, or None when it will."""
    if result.get("refused"):
        return f"I'd leave that one. {result['refused']}"
    points = int(result.get("points", 0))
    if points < WORTH_A_LOOK or service_named(result.get("service")) is None:
        return LOW_SCORE.format(points=points)
    budget = gig.get("budget")
    if isinstance(budget, dict) and budget.get("kind") == "hourly":
        return HOURLY
    if HOURLY_MARK.search(f"{gig.get('title', '')}\n{gig.get('text', '')}"):  # not only the budget parser decides
        return HOURLY
    return None


def verdict(result: Score) -> str:
    """The spoken verdict on one gig."""
    if result.refused:
        return f"I'd leave that one. {result.refused}"
    if result.service is None:
        return "That one doesn't match any service we offer, so I'd skip it."
    notes = ", ".join(result.reasons[:3])
    lead = "Worth a look" if result.worth_a_look else "Probably not worth it"
    return f"{lead}: it scores {result.points}. It {notes}."
