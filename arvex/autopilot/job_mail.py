"""The autopilot's mail jobs (#974): the gig, email, shop, platform and sales checks. Drafts only, never a send.

Moved out of `jobs.py` (#1735). `datetime` and `ask_ok` are read from `jobs` when a job runs, where tests patch them.
"""

from __future__ import annotations

import asyncio
import logging

from ..mail import MailNotSignedIn
from ..shop.inbox import TallyLog
from ..shop.sales import SHOPS, NotConnected
from . import jobs as _jobs
from . import platforms
from .job_base import AdapterBase, _guard, _plural, platform_file
from .job_settings import PLATFORM_REF
from .routine import NotBuiltYet

log = logging.getLogger(__name__)


class MailJobs(AdapterBase):
    async def email_check(self) -> str:
        return await _guard("email_check", self._email_check)

    async def sales_check(self) -> str:
        return await _guard("sales_check", self._sales_check)

    async def gig_check(self) -> str:
        return await _guard("gig_check", self._gig_check)

    async def _gig_check(self) -> str:
        """New gig alert emails, scored by the freelance skill (#857). Proposals come with #858. New
        PeoplePerHour buyer messages are said first, as one count-only alert (#1076)."""
        ctx = self._ctx()
        freelance = self._skill(ctx, "freelance", "the freelance worker")
        mail = freelance.mailbox(ctx)
        if mail is None:
            raise NotBuiltYet("mail isn't connected")
        try:
            messages = await freelance.message_alert(mail)
            found = await freelance.check_mail(mail)
        except MailNotSignedIn:
            raise NotBuiltYet("mail isn't connected") from None
        lead = _plural(messages, "new PeoplePerHour message", "new PeoplePerHour messages") + "; " if messages else ""
        if not found:
            return lead + "no new gigs"
        good = [r for _, r in found if r.worth_a_look]
        line = _plural(len(found), "new gig", "new gigs")
        if good:
            line += f", {len(good)} worth a look, best scores {max(r.points for r in good)}"
        return lead + line

    async def _email_check(self) -> str:
        ctx = self._ctx()
        shop = self._skill(ctx, "shop", "the shop")
        mail = shop.mail or getattr(ctx.assistant, "mail", None)
        if mail is None:
            raise NotBuiltYet("mail isn't connected")
        try:
            n = await shop.buyer_drafts(ctx, mail)
        except NotConnected:
            raise NotBuiltYet("Gumroad isn't connected") from None
        if n == 0:
            return "no new buyer mail"
        # One item per batch of drafts: a yes covers these drafts only, never a later batch with the same count.
        stamp = _jobs.datetime.now().strftime("%Y%m%d%H%M%S")
        await _jobs.ask_ok("send", _plural(n, "buyer reply draft", "buyer reply drafts"), ref=f"buyer-drafts:{stamp}")
        return _plural(n, "reply draft", "reply drafts")

    async def shop_check(self) -> str:
        return await _guard("shop_check", self._shop_check)

    async def _shop_check(self) -> str:
        """Sales and messages from the round-2 shop sites' mail (#1077), counts only. Reply drafts wait as one
        "send" item: they are addressed to nobody, so a yes means Dilshan pastes them on the sites."""
        ctx = self._ctx()
        shop = self._skill(ctx, "shop", "the shop")
        mail = shop.mail or getattr(ctx.assistant, "mail", None)
        try:
            if mail is None:
                raise MailNotSignedIn("no mailbox")
            tally, n = await shop.shop_drafts(ctx, mail)
        except MailNotSignedIn:
            try:
                await asyncio.to_thread(TallyLog(shop.store).no_mail, shop.clock().date())
            except OSError as exc:
                log.warning("The shop check file could not be saved (%s)", type(exc).__name__)
            raise NotBuiltYet("mail isn't connected") from None
        if n:
            stamp = _jobs.datetime.now().strftime("%Y%m%d%H%M%S")
            await _jobs.ask_ok("send", _plural(n, "shop reply draft to paste on the site",
                                               "shop reply drafts to paste on the sites"), ref=f"shop-drafts:{stamp}")
        return tally.result(n)

    async def platform_check(self) -> str:
        return await _guard("platform_check", self._platform_check)

    async def _platform_check(self) -> str:
        """Drafts only, like the email check: the mailbox view has no `send`, and nothing claims the OK ref."""
        ctx = self._ctx()
        shop = next((s for s in getattr(ctx.assistant, "skills", None) or [] if s.name == "shop"), None)
        mail = getattr(shop, "mail", None) or getattr(ctx.assistant, "mail", None)
        if mail is None:
            raise NotBuiltYet("mail isn't connected")
        generate, timeout = shop.reply_writer(ctx, "Platform reply") if shop is not None else (None, 0.0)
        store = platforms.PlatformStore(platform_file(ctx))
        today = _jobs.datetime.now().date()
        chosen = platforms.enabled(self.platform_setting, await asyncio.to_thread(store.off))
        if not chosen:
            return "no platforms to check"  # ARVEX_PLATFORM_CHECKS=none, or each one switched off by voice
        try:
            result = await platforms.check(mail, store, generate, today, chosen, timeout)
        except MailNotSignedIn:
            raise NotBuiltYet("mail isn't connected") from None
        if sum(result.drafts.values()):
            # One item per batch of drafts: a yes covers these drafts only, never a later batch with the same count.
            stamp = _jobs.datetime.now().strftime("%Y%m%d%H%M%S")
            await _jobs.ask_ok("send", result.ok_summary(), ref=PLATFORM_REF + stamp)
        return result.line()

    async def _sales_check(self) -> str:
        """Counts only, never amounts. Shop names only when both Gumroad and Leanpub are connected (#1074),
        and no colon or semicolon: the line is read inside "The sales check: ..."."""
        shop = self._skill(self._ctx(), "shop", "the shop")
        try:
            results = await shop.sync_sales()
        except NotConnected:
            raise NotBuiltYet("neither Gumroad nor Leanpub is connected") from None
        failed = [r for r in results.values() if isinstance(r, BaseException)]
        if len(failed) == len(results):
            raise failed[0]
        if len(results) == 1 or all(r is None for r in results.values()):
            added = next(iter(results.values()))
            if added is None:
                return "synced under a minute ago"
            return _plural(added, "new sale", "new sales") if added else "no new sales"
        if all(r == 0 for r in results.values()):
            return "no new sales"
        parts = []
        for source, added in results.items():
            name = SHOPS[source]
            if isinstance(added, BaseException):
                log.warning("Autopilot: the %s sync failed (%s)", name, type(added).__name__)
                parts.append(f"{name} unreachable")
            elif added is None:
                parts.append(f"{name} synced under a minute ago")
            else:
                parts.append(f"{_plural(added, 'new sale', 'new sales')} on {name}" if added else f"none on {name}")
        return ", ".join(parts)
