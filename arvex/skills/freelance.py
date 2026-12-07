"""Freelance by voice: 'what services do we offer?' (#855), the gig finder (#857) and Freelancer bids (#1082).

- "what services do we offer?" reads the services from `arvex.freelance.offer`.
- "any new gigs?" reads the best gigs of the last day that the hourly gig check scored.
- "check this gig: <text>" (typed or pasted) and "check the gig I copied" score one gig on the spot.
- "any PeoplePerHour messages?" counts the unread PeoplePerHour buyer message emails (#1076), and the hourly
  gig check says "You have a new PeoplePerHour message." once per new one.
- "draft a Freelancer bid for the top gig" fills in a fixed-price bid template (`arvex.freelance.bids`) and puts
  it on the clipboard, at most 5 a Melbourne day; "how many bids are left today?" says how many remain.

Scoring and bids are local, with no call to Claude. Gig text is data from strangers: it is only matched against
keyword lists, and ARVEX never applies, submits bids or messages anyone. Hourly gigs, contests, never-take gigs
and gigs under 50 points are never drafted. A buyer message is only counted: its sender, text and links are never
read out.

The lines and words are in `_freelance_lines`, the gig and bid answers in `_freelance_gigs`; their names are
re-exported here.
"""

from __future__ import annotations

import asyncio
import datetime as dt
import logging
from collections.abc import Callable

from arvex.freelance.gigs import HOURLY_RATE, GigStore, count_messages, new_messages, remember_messages
from arvex.freelance.offer import spoken_line
from arvex.mail import MailError, MailNotSignedIn

from . import Skill, SkillContext, env_float
from ._freelance_gigs import FreelanceGigs
from ._freelance_lines import (  # noqa: F401  (re-exported: callers import them from here)
    _ASK,
    _COPIED,
    _DRAFT,
    _FILLER,
    _LEFT,
    _NEW_GIGS,
    _PASTED,
    _PPH,
    _PPH_MESSAGES,
    _SUBMIT,
    ALL_LEFT,
    CAP_REACHED,
    DRAFTED,
    HOURLY,
    LAST_ONE,
    LEFT,
    LOW_SCORE,
    MIN_GIG_WORDS,
    NO_CLIPBOARD,
    NO_COPY,
    NO_FREELANCER,
    NO_GIGS,
    NONE_LEFT,
    NOT_SAVED,
    ON_CLIPBOARD,
    ONLY_CONTESTS,
    SAID_PPH_COUNT,
    SAID_PPH_COUNT_ONE,
    SAID_PPH_MANY,
    SAID_PPH_NO_MAIL,
    SAID_PPH_NONE,
    SAID_PPH_ONE,
    SUBMIT_IS_YOURS,
    TIMEZONE,
    TOO_SHORT,
    _plain,
    bid_refusal,
    melbourne_day,
    pph_alert,
    pph_count,
    verdict,
)
from .shop import MAIL_FAILED

log = logging.getLogger(__name__)

MAIL_TIMEOUT = 30.0  # seconds the mail count may take
NOTIFY_TIMEOUT = 20.0  # seconds the message alert may take before it is given up


class FreelanceSkill(FreelanceGigs, Skill):
    name = "freelance"

    def __init__(self, store: GigStore | None = None, clipboard=None,
                 clock: Callable[[], dt.datetime] = dt.datetime.now) -> None:
        self.store = store
        self.clipboard = clipboard
        self.clock = clock
        self.rate = HOURLY_RATE
        self._ctx: SkillContext | None = None
        self._bid_lock = asyncio.Lock()  # one draft at a time, so two can't both take the last slot

    def setup(self, ctx: SkillContext) -> bool:
        self._ctx = ctx
        self.rate = env_float("ARVEX_FREELANCE_RATE", HOURLY_RATE)
        if self.store is None:
            self.store = GigStore()
        return True

    def match(self, text: str) -> tuple[str, str] | None:
        pasted = _PASTED.match(text or "")
        if pasted:
            return ("paste", pasted.group(1).strip())
        t = _plain(text)
        if _ASK.fullmatch(t):
            return "services"
        if _NEW_GIGS.fullmatch(t):
            return ("new", "")
        if _COPIED.fullmatch(t):
            return ("copied", "")
        if _PPH_MESSAGES.fullmatch(t):
            return ("pph", "")
        if _DRAFT.fullmatch(t):
            return ("bid", "")
        if _LEFT.fullmatch(t):
            return ("bids left", "")
        if _SUBMIT.fullmatch(t):
            return ("submit", "")
        return None

    async def run(self, ctx: SkillContext, request) -> str:
        kind, text = request if isinstance(request, tuple) else (request, "")
        if kind == "services":
            return spoken_line()
        if kind == "pph":
            return await self.pph_messages(ctx)
        if kind == "new":
            return self.new_gigs()
        if kind == "bid":
            async with self._bid_lock:
                return await self.draft_bid()
        if kind == "bids left":
            return self.bids_left()
        if kind == "submit":
            return SUBMIT_IS_YOURS
        if kind == "copied":
            text = self._clipboard_text()
            if not text:
                return NO_CLIPBOARD
        return self.check_text(text)

    @staticmethod
    def mailbox(ctx: SkillContext):
        """The mailbox the gig check and the PeoplePerHour question read: the shop's, else ARVEX's own."""
        assistant = getattr(ctx, "assistant", None)
        shop = next((s for s in getattr(assistant, "skills", None) or [] if s.name == "shop"), None)
        return getattr(shop, "mail", None) or getattr(assistant, "mail", None)

    async def pph_messages(self, ctx: SkillContext) -> str:
        """"Any PeoplePerHour messages?": the unread PeoplePerHour message emails, as a count only."""
        mail = self.mailbox(ctx)
        if mail is None:
            return SAID_PPH_NO_MAIL
        try:
            n = await asyncio.wait_for(count_messages(mail), MAIL_TIMEOUT)
        except MailNotSignedIn:
            return SAID_PPH_NO_MAIL
        except (MailError, asyncio.TimeoutError, OSError) as exc:
            log.info("PeoplePerHour messages not counted (%s)", type(exc).__name__)
            return MAIL_FAILED
        return pph_count(n)

    async def message_alert(self, mail) -> int:
        """The gig check's first step: say once how many new PeoplePerHour messages came in, through the
        notifier, so quiet hours and the alert settings hold it like other alerts. Reads only."""
        if self.store is None:
            self.store = GigStore()
        ids = await new_messages(mail, self.store)
        n = len(ids)
        if n == 0:
            return 0
        notifier = getattr(self._ctx, "notifier", None)
        if notifier is None:
            log.warning("No notifier yet; a PeoplePerHour message alert was not said.")
            return n
        try:
            await asyncio.wait_for(notifier.notify(pph_alert(n)), NOTIFY_TIMEOUT)  # normal urgency
        except asyncio.TimeoutError:
            log.warning("The PeoplePerHour message alert took longer than %.0f s and was given up", NOTIFY_TIMEOUT)
            return n
        remember_messages(self.store, ids)  # only once said, so a lost alert is tried again next check
        return n
