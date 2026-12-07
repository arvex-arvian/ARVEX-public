"""A monthly cap on what ARVEX spends on the Claude API (#223).

`ARVEX_CLAUDE_MONTHLY_CAP_USD` sets the cap in US dollars (blank or 0 = no cap). Spending is read from the usage
ledger (`arvex/usage.py`): only `api` calls count, since the Max plan and free models cost nothing extra. At 80%
ARVEX says so once a month; at the cap live chat stops calling Claude until the 1st, and says why. The cap gates
live chat only: other features that call the API (chat summaries, Short scripts, autopilot drafts) still run and
their cost still counts toward the month. Commands that ARVEX answers itself (timers, the PC, shop and Shorts
commands) keep working.

The ledger is read at most once a minute, off the event loop, so a turn never waits on the disk for long.
"""

from __future__ import annotations

import asyncio
import logging
import time
from collections.abc import Callable
from datetime import datetime

from .config import _env_str
from .usage import API, UsageLedger, period_start
from .usage import ledger as default_ledger

log = logging.getLogger(__name__)

ENV = "ARVEX_CLAUDE_MONTHLY_CAP_USD"
WARN_AT = 0.8
CACHE_SECONDS = 60.0
READ_TIMEOUT = 2.0  # a slow disk never holds a reply: the last known figure is used instead

OK, WARN, OVER = "ok", "warn", "over"

SAID_WARN = "Heads up, sir: Claude has used {pct} percent of this month's {cap} budget."
SAID_OVER = ("I've reached this month's Claude budget of {cap}, sir, so I won't use Claude for our chats until the "
             "1st. Timers, the PC and my other built-in commands still work.")


def dollars(amount: float) -> str:
    """'$12.40' for speech and logs; whole amounts without cents ('$20')."""
    return f"${amount:,.0f}" if abs(amount - round(amount)) < 0.005 else f"${amount:,.2f}"


def cap_from_env() -> float:
    """The cap in dollars, or 0 for none. Not a number or negative is no cap, with one warning."""
    raw = _env_str(ENV, "").strip().lstrip("$")
    if not raw:
        return 0.0
    try:
        cap = float(raw)
    except ValueError:
        log.warning("%s must be a number of US dollars; no monthly cap is set.", ENV)
        return 0.0
    if cap < 0 or cap != cap or cap == float("inf"):
        log.warning("%s must be 0 or more; no monthly cap is set.", ENV)
        return 0.0
    return cap


class SpendCap:
    def __init__(self, cap_usd: float, ledger: UsageLedger = default_ledger,
                 clock: Callable[[], datetime] = lambda: datetime.now().astimezone(),
                 monotonic: Callable[[], float] = time.monotonic) -> None:
        self.cap_usd = max(0.0, cap_usd)
        self.ledger = ledger
        self.clock = clock
        self.monotonic = monotonic
        self._spent: float | None = None
        self._read_at = float("-inf")
        self._month: tuple[int, int] | None = None
        self._warned_month: tuple[int, int] | None = None

    @classmethod
    def from_env(cls, ledger: UsageLedger = default_ledger) -> SpendCap:
        return cls(cap_from_env(), ledger)

    @property
    def on(self) -> bool:
        return self.cap_usd > 0

    async def spent(self) -> float:
        """API dollars spent this calendar month (local time). Cached for a minute; a new month reads again."""
        now = self.clock()
        month = (now.year, now.month)
        fresh = self._spent is not None and month == self._month
        if fresh and self.monotonic() - self._read_at < CACHE_SECONDS:
            return self._spent
        try:
            summary = await asyncio.wait_for(self.ledger.summary_since(period_start("month", now)), READ_TIMEOUT)
            self._spent = summary.sources[API].cost_usd
            self._month = month
            self._read_at = self.monotonic()
        except asyncio.CancelledError:
            raise
        except Exception as exc:
            log.warning("Could not read this month's Claude spending (%s)", type(exc).__name__)
            if not fresh:
                return 0.0  # never block chat on an unreadable ledger
        return self._spent

    def note_spent(self, cost_usd: float) -> None:
        """Add a call's cost straight away, so a busy minute can't run far past the cap between reads."""
        if self._spent is not None and cost_usd > 0:
            self._spent += cost_usd

    async def state(self) -> str:
        if not self.on:
            return OK
        spent = await self.spent()
        if spent >= self.cap_usd:
            return OVER
        return WARN if spent >= self.cap_usd * WARN_AT else OK

    async def before_turn(self) -> tuple[bool, str]:
        """(may call Claude, a line to say first or ''). The warning is said once a month."""
        state = await self.state()
        if state == OVER:
            log.info("Claude monthly budget reached; live chat paused until the 1st.")
            return False, SAID_OVER.format(cap=dollars(self.cap_usd))
        if state == WARN:
            now = self.clock()
            month = (now.year, now.month)
            if self._warned_month != month:
                self._warned_month = month
                pct = int(100 * (self._spent or 0.0) / self.cap_usd)
                return True, SAID_WARN.format(pct=pct, cap=dollars(self.cap_usd))
        return True, ""

    async def status_line(self) -> str:
        """What "how much have I spent on Claude this month?" says."""
        spent = await self.spent()
        line = f"This month Claude has cost {dollars(spent)} on the API"
        if not self.on:
            return line + ", with no monthly cap set."
        left = max(0.0, self.cap_usd - spent)
        if spent >= self.cap_usd:
            return line + f", which is over the {dollars(self.cap_usd)} cap, so live chat is paused until the 1st."
        return line + f", out of a {dollars(self.cap_usd)} cap. {dollars(left)} left."
