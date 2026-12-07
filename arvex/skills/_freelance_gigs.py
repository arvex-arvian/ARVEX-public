"""`freelance`'s gigs and bids: check a gig, read the best new ones, and draft a Freelancer bid (#857, #1082)."""

from __future__ import annotations

import asyncio
import datetime as dt
import logging

from arvex.freelance.bids import DAILY_CAP, fill, service_named, short_title
from arvex.freelance.gigs import GigStore, check_mail, gig_from_paste, score, spoken_gig

from ._freelance_lines import (
    ALL_LEFT,
    CAP_REACHED,
    DRAFTED,
    LAST_ONE,
    LEFT,
    MIN_GIG_WORDS,
    NO_COPY,
    NO_FREELANCER,
    NO_GIGS,
    NONE_LEFT,
    NOT_SAVED,
    ON_CLIPBOARD,
    ONLY_CONTESTS,
    TOO_SHORT,
    bid_refusal,
    melbourne_day,
    verdict,
)

log = logging.getLogger("arvex.skills.freelance")  # the skill's own logger, as before the split


class FreelanceGigs:
    """`FreelanceSkill`'s gig and bid answers. Uses its `store`, `clipboard`, `clock` and `rate`."""

    def _clipboard_text(self) -> str:
        clipboard = self.clipboard
        if clipboard is None:
            from .clipboard import make_adapter
            clipboard = self.clipboard = make_adapter()
        try:
            return (clipboard.read_text() or "").strip()
        except Exception as exc:  # busy, private or unavailable: one plain line either way
            log.info("Clipboard not read for a gig (%s)", type(exc).__name__)
            return ""

    def _copy(self, text: str) -> bool:
        clipboard = self.clipboard
        if clipboard is None:
            from .clipboard import make_adapter
            clipboard = self.clipboard = make_adapter()
        try:
            clipboard.write_text(text)
        except Exception as exc:  # busy, unavailable or off Windows: one plain line either way
            log.info("Bid not copied to the clipboard (%s)", type(exc).__name__)
            return False
        return True

    def _left(self, day: str) -> int:
        done = self.store.bids_on(day) if self.store is not None else []
        return max(0, DAILY_CAP - len(done))

    def bids_left(self) -> str:
        left = self._left(melbourne_day(self.clock()))
        if left == 0:
            return NONE_LEFT
        if left == DAILY_CAP:
            return ALL_LEFT
        return LEFT.format(left=left)

    async def draft_bid(self) -> str:
        """Fill in a fixed-price bid for the best Freelancer gig of the last day and copy it. Never submits."""
        if self.store is None:
            self.store = GigStore()
        now = self.clock()
        day = melbourne_day(now)
        if self._left(day) == 0:
            return CAP_REACHED
        done = set(self.store.drafted)
        # "The top gig" looks back a rolling 24 hours, like "any new gigs?"; the cap counts the Melbourne date.
        # Both are meant: a gig found at 11 pm is still the top gig after midnight, but the count starts again.
        since = (now - dt.timedelta(days=1)).isoformat(timespec="seconds")
        freelancer = [(g, s) for g, s in self.store.recent(since) if g.get("site") == "Freelancer"]
        projects = [(g, s) for g, s in freelancer if g.get("kind") != "contest" and g.get("id") not in done]
        if not projects:
            return ONLY_CONTESTS if any(g.get("kind") == "contest" for g, _ in freelancer) else NO_FREELANCER
        draftable = [(g, s) for g, s in projects if bid_refusal(g, s) is None]
        if not draftable:  # say why the best one is out
            return bid_refusal(*projects[0]) or NO_FREELANCER
        gig, result = draftable[0]
        service = service_named(result.get("service"))
        bid = fill(service, str(gig.get("title", "")), gig.get("budget")) if service else None
        if bid is None:
            return NO_FREELANCER
        if not await asyncio.to_thread(self._copy, bid.text):
            return NO_COPY  # not counted
        self.store.add_bid(day, str(gig.get("id", "")))
        said = DRAFTED.format(title=short_title(bid.title), price=bid.price, days=bid.days)
        try:  # on the loop, like check_text and check_mail, so the gig check can't change the store mid-save
            self.store.save()
        except OSError as exc:
            log.warning("Today's bid count couldn't be saved (%s)", type(exc).__name__)
            return said + NOT_SAVED
        left = self._left(day)
        return said + (LAST_ONE if left == 0 else ON_CLIPBOARD.format(left=left))

    def check_text(self, text: str) -> str:
        if len(text.split()) < MIN_GIG_WORDS:
            return TOO_SHORT
        gig = gig_from_paste(text, self.clock())
        result = score(gig, self.rate)
        if self.store is not None:
            self.store.add(gig, result)
            try:
                self.store.save()
            except OSError as exc:
                log.warning("The gig list couldn't be saved (%s)", type(exc).__name__)
        return verdict(result)

    def new_gigs(self) -> str:
        since = (self.clock() - dt.timedelta(days=1)).isoformat(timespec="seconds")
        best = self.store.best(3, since) if self.store is not None else []
        if not best:
            return NO_GIGS
        lines = [spoken_gig(g, s) for g, s in best]
        head = "One gig worth a look: " if len(lines) == 1 else f"{len(lines)} gigs worth a look. Best: "
        return head + lines[0] + "." + "".join(f" Then {line}." for line in lines[1:])

    async def check_mail(self, mail) -> list:
        """The hourly gig check: score new gig alert emails. Reads only."""
        if self.store is None:
            self.store = GigStore()
        return await check_mail(mail, self.store, self.clock, self.rate)
