"""Apify earnings by voice (#1073): "how much did Apify make this month?" and "... last month?".

ARVEX answers itself, in one short sentence. The numbers come from the Analytics export Dilshan saves in
`data/earning/apify/` (`arvex/shop/apify_export.py`, #1250): a local file read, no network and no token, because
Apify has no earnings API we could confirm. The month cache and the money lines are `arvex/shop/apify.py`.
No `tools()`: Claude never sees the amounts, and the amount goes to speech only, never to memory.

The autopilot's monthly `apify_check` (`autopilot/jobs.py`, the 1st at 9 AM) calls `check()` here for last month
and keeps the value in the cache; its note names the month and never the amount, so a push to the phone carries
no money. Ask by voice and the cached value answers at once.
"""

from __future__ import annotations

import asyncio
import datetime as dt
import logging
import re
from collections.abc import Callable
from pathlib import Path

from ..config import DEFAULT_DB_PATH
from ..shop import apify as ap
from . import Skill, SkillContext, strip_fillers

log = logging.getLogger(__name__)

# Strict, and it must say "apify", so Gumroad's "how are sales?" and "any sales today?" never land here.
_ASK = re.compile(r"how much (?:did |has )?apify (?:make|made|earn|earned)(?: so far)? (this|last) month(?: so far)?")
_EXTRA = ("can you", "could you", "tell me", "do you know")

NOT_CONNECTED = "I don't have an Apify export yet; save it to data/earning/apify."
CANT_READ = "I couldn't read the Apify export."
FAILED = "I couldn't check Apify just now."
NO_API = "I can't read Apify earnings yet. The Apify Console shows them."  # only an injected HttpApify gets this


def not_in_export(ym: str) -> str:
    """The export was read but has no row for `ym`: it is too old, not broken."""
    return f"The Apify export has nothing for {ap.month_name(ym)} yet; save a newer one."


def earnings_line(earned: ap.MonthEarnings, which: str, stale: bool = False) -> str:
    """"Apify made about $12.40 so far this month." `which` is "this" or "last"; `stale` is the last value seen."""
    when = "this month" if which == "this" else "last month"
    if earned.net_cents <= 0:
        amount = "nothing"
    else:
        amount = f"about {ap.money(earned.net_cents)}"
    if stale:
        line = f"I couldn't read the Apify export. Last I saw, it had made {amount} {when}"
    elif which == "this":
        line = f"Apify made {amount} so far this month"
    else:
        line = f"Apify made {amount} last month"
    if which == "last" and not earned.final:
        line += ", not final yet"
    return line + "."


class ApifySkill(Skill):
    name = "apify"

    def __init__(self, client: ap.ApifyEarnings | None = None, cache: ap.EarningsCache | None = None,
                 clock: Callable[[], dt.datetime] = dt.datetime.now) -> None:
        self.client = client  # tests give a fake; otherwise the export in data/earning/apify/
        self.cache = cache
        self.clock = clock  # naive local time: "this month" is the month on this PC
        self._lock = asyncio.Lock()

    def setup(self, ctx: SkillContext) -> bool:
        if self.cache is None:
            data = Path(getattr(ctx.settings, "db_path", None) or DEFAULT_DB_PATH).parent
            self.cache = ap.EarningsCache(data / "earning" / ap.CACHE_FILE)
        return True

    def match(self, text: str) -> str | None:
        m = _ASK.fullmatch(strip_fillers(text, _EXTRA))
        return m.group(1) if m else None

    def month_for(self, which: str) -> str:
        """The month "this" or "last" means right now, as "2026-10"."""
        ym = ap.month_of(self.clock().date())
        return ym if which == "this" else ap.shift_month(ym, -1)

    def _client(self, whole_month: bool = False) -> ap.ApifyEarnings:
        if self.client is not None:
            return self.client
        assert self.cache is not None
        # Never HttpApify: its URL is a guess (#1250). The export folder sits next to the cache file.
        folder = self.cache.path.parent / ap.EXPORT_DIR
        return ap.ExportFile(folder, today=lambda: self.clock().date(), whole_month=whole_month)

    async def _earnings(self, client: ap.ApifyEarnings, ym: str) -> tuple[ap.MonthEarnings, bool]:
        """The month's earnings and whether they are current: a fresh read that is cached (the export is a local
        file, 2 s at most, read every time so a newly saved export counts at once; an injected client's value
        fetched under an hour ago is reused); if it can't be read, the last value seen, flagged False. Raises
        NotConnected when there is no export at all, and EarningsUnavailable when there is no value."""
        assert self.cache is not None
        async with self._lock:  # two asks at once fetch once
            now = self.clock()
            cached = await asyncio.to_thread(self.cache.get, ym)
            if cached is not None and cached.fresh(now) and not isinstance(client, ap.ExportFile):
                return cached.earnings, True
            try:
                earned = await client.month(ym)
            except ap.NotConnected:
                raise  # no export saved: say how to set it up, not an old value
            except ap.EarningsUnavailable:
                if cached is None:
                    raise
                return cached.earnings, False
            try:
                await asyncio.to_thread(self.cache.put, earned, now)
            except OSError as exc:
                log.warning("The Apify earnings cache could not be written (%s)", type(exc).__name__)
            return earned, True

    async def run(self, ctx: SkillContext, which: str) -> str:
        ym = self.month_for(which)
        try:
            earned, current = await self._earnings(self._client(), ym)
        except ap.NotConnected:
            return NOT_CONNECTED
        except ap.NoEarningsApi:
            return NO_API
        except ap.MonthNotInExport:
            return not_in_export(ym)
        except ap.EarningsUnavailable:
            return CANT_READ
        except Exception as exc:
            log.warning("Checking Apify failed (%s)", type(exc).__name__)  # no traceback: it could carry the token
            return FAILED
        return earnings_line(earned, which, stale=not current)

    async def check(self, ym: str) -> str:
        """The autopilot's monthly check: fetch and cache `ym`, and return its result line, which names the month
        and never the amount. Raises NotConnected (no export saved after `ym` ended, so part of a month is never
        cached as the month), NoEarningsApi (an injected HttpApify got a 404) or EarningsUnavailable (no current
        value)."""
        earned, current = await self._earnings(self._client(whole_month=True), ym)
        if not current:
            raise ap.EarningsUnavailable("the Apify export could not be read")
        return f"{ap.month_name(earned.ym)}'s first numbers are in; ask me how much Apify made last month"
