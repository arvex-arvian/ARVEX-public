"""The shop skill's buyer reply drafts (#865) and shop check (#1077), moved out of `shop.py` (#1745)."""

from __future__ import annotations

import asyncio
import datetime as dt
import difflib

from ..jobs import TooManyJobs
from ..mail import MailError
from ..pause import ToolsPaused
from ..shop import buyers as buy
from ..shop import inbox
from ..shop import listing as lst
from ..shop import sales as sl
from . import SkillContext
from .shop_phrases import (
    _PAREN,
    ALREADY,
    BUSY,
    CHECKING,
    DRAFTS_FAILED,
    LISTING_CUTOFF,
    MAIL_FAILED,
    NO_BUYER_MAIL,
    NO_GUMROAD_FOR_MAIL,
    NO_JOBS,
    NO_MAIL,
    NOT_CONNECTED,
    PAUSED,
    _count,
    log,
)


class BuyersMixin:
    """The buyer replies, the shop check's drafts and tally, mixed into ShopSkill (#1745)."""

    async def _buyer_replies(self, ctx: SkillContext) -> str:
        try:
            self._client()
        except sl.NotConnected:
            return NOT_CONNECTED
        mail = self.mail or getattr(ctx.assistant, "mail", None)
        if mail is None:
            return NO_MAIL
        jobs = getattr(ctx.assistant, "jobs", None)
        if jobs is None:
            return NO_JOBS
        if any(j.label == "buyer replies" for j in jobs.running()):
            return ALREADY

        async def work() -> None:
            await self._draft_replies(ctx, mail)

        try:
            jobs.start_task("buyer replies", work)
        except ToolsPaused:
            return PAUSED
        except TooManyJobs:
            return BUSY
        return CHECKING

    async def _draft_replies(self, ctx: SkillContext, mail) -> None:
        """The job. Buyers' emails come from a live fetch and stay in this function's memory."""
        try:
            n = await self.buyer_drafts(ctx, mail)
            if n == 0:
                said = NO_BUYER_MAIL
            else:
                said = (f"I drafted {_count(n)} {'reply' if n == 1 else 'replies'}. "
                        "They're in your drafts for you to check and send.")
        except sl.SalesUnavailable:
            said = NO_GUMROAD_FOR_MAIL
        except MailError:
            said = MAIL_FAILED
        except Exception as exc:
            log.warning("Drafting buyer replies failed (%s)", type(exc).__name__)  # no traceback: buyer mail
            said = DRAFTS_FAILED
        if ctx.notifier is not None:
            await ctx.notifier.notify(said)

    def reply_writer(self, ctx: SkillContext, what: str = "Buyer reply") -> tuple[buy.Generate | None, float]:
        """The Claude call and timeout the buyer drafts use, for the autopilot's platform check (#1090)."""
        generate = self.generate or self._brain_generate(ctx, buy.MAX_TOKENS, what, buy.DRAFT_TIMEOUT)
        return generate, self._draft_timeout(buy.DRAFT_TIMEOUT)

    async def buyer_drafts(self, ctx: SkillContext, mail) -> int:
        """Save reply drafts for new buyer mail and return how many; the voice command and the autopilot's
        email check (#974) share it. One run at a time, so a mail is never drafted twice.

        Raises NotConnected, SalesUnavailable or MailError."""
        async with self._replies_lock:
            since = self.clock().date() - dt.timedelta(days=buy.LOOKBACK_DAYS)
            sold, buyers = await self._client().sales(since)
            await asyncio.to_thread(self._sales_ledger().add, sold)
            generate = self.generate or self._brain_generate(ctx, buy.MAX_TOKENS, "Buyer reply", buy.DRAFT_TIMEOUT)
            return await buy.draft_replies(mail, buyers, self._facts_for, generate, buy.Replied(self.store),
                                           self.clock().date(), timeout=self._draft_timeout(buy.DRAFT_TIMEOUT))

    async def shop_drafts(self, ctx: SkillContext, mail) -> tuple[inbox.Tally, int]:
        """The autopilot's shop check (#1077): today's counts from the shop sites' mail and reply drafts (to
        nobody) for their messages. Shares the buyer replies' lock, since both write `replied.json`.

        Raises MailError (MailNotSignedIn when mail isn't signed in)."""
        async with self._replies_lock:
            today = self.clock().date()
            ledger = self._sales_ledger()
            gumroad = None
            if await asyncio.to_thread(ledger.synced_at) is not None:
                gumroad = await asyncio.to_thread(ledger.read)
            generate = self.generate or self._brain_generate(ctx, buy.MAX_TOKENS, "Shop reply", buy.DRAFT_TIMEOUT)
            return await inbox.check(mail, inbox.TallyLog(self.store), buy.Replied(self.store), generate, today,
                                     gumroad, timeout=self._draft_timeout(buy.DRAFT_TIMEOUT))

    async def _shop_tally(self) -> str:
        """"How are the new shops doing?": the shop check's counts for today, from its file. No Claude, no network."""
        try:
            tally = await asyncio.to_thread(inbox.TallyLog(self.store).read)
        except Exception as exc:
            log.warning("The shop check could not be read (%s)", type(exc).__name__)
            return inbox.UNREADABLE
        return inbox.spoken(tally, self.clock().date())

    async def _facts_for(self, product: str) -> lst.Facts:
        """Facts for the product a buyer bought: the local idea it is closest to, else just its name."""
        query = product.lower()
        scored = [(difflib.SequenceMatcher(None, query, _PAREN.sub("", i.title).lower()).ratio(), i)
                  for i in self.ideas] if query else []
        best = max(scored, key=lambda s: s[0], default=None)
        if best is not None and best[0] >= LISTING_CUTOFF:
            try:
                return await asyncio.to_thread(lst.product_facts, best[1].id, self.store, self.ideas)
            except Exception:
                log.warning("Product facts for a buyer reply failed", exc_info=True)
        return lst.Facts(id="", title=product or "the product", one_line="", features=[], price_usd=None)
