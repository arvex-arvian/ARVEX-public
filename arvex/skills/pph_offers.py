"""PeoplePerHour offers by voice (#1077): "post today's People Per Hour offer", "which People Per Hour offer is
next?" and "mark the People Per Hour offer as published".

ARVEX fills one offer a day from the office's offers file (`freelance/pph_offers.py`) in its own Chrome window, on
the new offer form Dilshan has open there, and stops before Publish: Publish, Submit, Upload and the cover are his.
Opening and filling go through the browser tools' gate (`browser_open`, `browser_fill`), so a pause, a switched-off
tool or a stricter `permissions.toml` applies here too. People Per Hour must be in ARVEX_BROWSER_SITES. Voice only:
no autopilot job, so the browser never opens while Dilshan is away. No call to Claude.

Progress is `data/pph/progress.json` (`freelance/pph_progress.py`): the next day and the date of the last fill.
"""

from __future__ import annotations

import asyncio
import datetime as dt
import logging
from collections.abc import AsyncIterator, Callable
from pathlib import Path

from ..browser import BrowserPool, BrowserUnavailable, PoolFull
from ..browser.pool import BUSY_STATES, STILL_FILLING
from ..freelance import pph_progress
from ..freelance.pph_offers import OFFERS_FILE, Offer, OfferFileError, parse_offers
from . import Skill, SkillContext, Tier, strip_fillers
from ._pph_offers_fill import has_form, offer_parts, signed_out
from ._pph_offers_job import start
from ._pph_offers_words import (
    ALL_DONE,
    ALREADY_MARKED,
    ALREADY_TODAY,
    MARKED,
    MARKED_LAST,
    NEVER_FILLED,
    NEXT,
    NO_BROWSER,
    NO_FILE,
    NO_FORM,
    NOT_LISTED,
    NOT_READ,
    NOT_SIGNED_IN,
    PHRASES,
    PUBLISH_YOURS,
    SAVE_FAILED,
    STARTED,
)
from .browser import BrowserFillTool, BrowserOpenTool, BrowserSkill
from .browser_commands import _gate
from .browser_sitelist import STARTING

log = logging.getLogger(__name__)

SITE_KEY = "pph"
_EXTRA = ("can you", "could you", "tell me", "now", "for me")


class PphOffersSkill(Skill):
    name = "pph_offers"

    def __init__(self, offers_file: Path = OFFERS_FILE, progress_file: Path = pph_progress.DEFAULT_PATH,
                 today: Callable[[], dt.date] = dt.date.today) -> None:
        self.offers_file = offers_file
        self.progress_file = progress_file
        self.today = today
        # The fill date last marked as published, so a misheard second "mark it" can't skip a day. Kept in memory
        # only (the progress file holds just two keys), so a restart forgets it.
        self._marked_fill: dt.date | None = None

    def tier_for(self, request: object) -> Tier:
        # Filling acts in the browser and marking moves the list on: voice lock keeps both to Dilshan's voice.
        return Tier.CONFIRM if request in ("post", "mark") else Tier.SAFE

    def match(self, text: str) -> str | None:
        t = strip_fillers(text, _EXTRA)
        return next((kind for kind, pattern in PHRASES if pattern.fullmatch(t)), None)

    async def run(self, ctx: SkillContext, request: str) -> str | AsyncIterator[str]:
        if request == "publish":
            return PUBLISH_YOURS
        if request == "read":
            return NOT_READ
        try:
            offers = await asyncio.to_thread(parse_offers, self.offers_file)
        except OfferFileError as exc:
            log.warning("The People Per Hour offers file can't be used: %s", exc)
            return NO_FILE
        progress = await asyncio.to_thread(pph_progress.load, self.progress_file)
        offer = offers[progress.next_day - 1] if progress.next_day <= len(offers) else None
        if request == "mark":
            return await self._mark(progress, offers)
        if offer is None:
            return ALL_DONE
        if request == "next":
            return NEXT.format(day=offer.day, short=offer.short, price=offer.price_usd, days=offer.delivery_days)
        if progress.filled_today(self.today()):
            return ALREADY_TODAY  # filled and marked, or filled and waiting: the two keys can't tell which
        pool = next((s.pool for s in getattr(ctx.assistant, "skills", None) or () if isinstance(s, BrowserSkill)),
                    None)
        if pool is None:
            return NO_BROWSER
        if SITE_KEY not in pool.sites:
            return NOT_LISTED
        return self._post(ctx, pool, offer)

    async def _mark(self, progress: pph_progress.Progress, offers: list[Offer]) -> str:
        if progress.next_day > len(offers):
            return ALL_DONE
        day = progress.next_day
        if progress.last_filled is None:
            return NEVER_FILLED.format(day=day)
        if progress.last_filled == self._marked_fill:  # a second "mark it" with no fill since would skip a day
            return ALREADY_MARKED.format(day=day)
        self._marked_fill = progress.last_filled
        try:
            await asyncio.to_thread(pph_progress.save, progress.published(), self.progress_file)
        except OSError as exc:
            log.warning("The People Per Hour progress wasn't saved (%s)", type(exc).__name__)
            self._marked_fill = None
            return SAVE_FAILED
        if day >= len(offers):
            return MARKED_LAST.format(day=day, n=len(offers))
        nxt = offers[day]
        return MARKED.format(day=day, next=nxt.day, short=nxt.short)

    async def _post(self, ctx: SkillContext, pool: BrowserPool, offer: Offer) -> AsyncIterator[str]:
        window = pool.get(SITE_KEY)
        if window is not None and window.state in BUSY_STATES:
            yield STILL_FILLING.format(site=window.name)
            return
        opener = BrowserOpenTool(pool.primary, pool)
        refused = await _gate(ctx, opener, {"site": SITE_KEY, "task": f"Day {offer.day} offer"})
        if refused:
            yield refused
            return
        if window is None and not pool.primary.connected:
            yield STARTING + " "
        try:
            window = await pool.open(SITE_KEY, f"Day {offer.day} offer")
            session = window.session
            if session.site is None or session.off_list:  # too slow to load, or sent off the site
                yield window.line
                return
            state = await session.read()
        except PoolFull as full:
            yield full.line
            return
        except BrowserUnavailable as exc:
            yield exc.line
            return
        url = session.page.url if session.page is not None else ""
        if signed_out(url, state):
            yield NOT_SIGNED_IN
            return
        if not has_form(state):
            yield NO_FORM
            return
        fields = [{"label": key, "value": value} for key, value in offer_parts(offer).items()]
        refused = await _gate(ctx, BrowserFillTool(pool.primary, pool), {"fields": fields, "window": SITE_KEY})
        if refused:
            yield refused
            return
        try:
            start(pool, window, offer, lambda: self._filled(offer))
        except BrowserUnavailable as exc:
            yield exc.line
            return
        yield STARTED.format(day=offer.day, short=offer.short)

    async def _filled(self, offer: Offer) -> None:
        """The day's offer is in the form: no second fill today, and "mark it" may count it."""
        try:
            progress = await asyncio.to_thread(pph_progress.load, self.progress_file)
            if progress.next_day == offer.day:
                await asyncio.to_thread(pph_progress.save, progress.filled(self.today()), self.progress_file)
        except OSError as exc:
            log.warning("The People Per Hour progress wasn't saved (%s)", type(exc).__name__)
