"""The round-3 platforms' daily check (#1090): Freelancer.com, Legiit, Payhip, TeePublic and Redbubble.

ARVEX reads the notification mail these sites send to the Earning mailbox: no site login, no scraping, no
API key. A mail counts only when its sender's domain is one of the five (or a subdomain of one). It is
sorted as a message, a sale or other by subject and snippet rules, with no call to Claude. Each new
message gets a reply draft through the shop's buyer-draft code (`shop/buyers.py`), saved as a draft only:
the mailbox view used here has no `send`. Mail text goes to Claude only as the `customer_text_untrusted`
data field, and the reply has links and email addresses removed.

`data/autopilot/platforms.json` (git-ignored) keeps today's counts per platform, the mail ids already
handled, the messages still waiting for a draft and the platforms switched off by voice. Never amounts,
names, addresses or quotes. Only unread mail is seen: a notification Dilshan opened first isn't counted.

Split in #1735: the platform list and mail rules live in `platform_rules.py`, the file in `platform_store.py`
and what ARVEX says in `platform_spoken.py`. Every name that moved is imported back here, so
`from arvex.autopilot.platforms import X` works.
"""

from __future__ import annotations

import asyncio
import datetime as dt
import logging
import re
from dataclasses import dataclass, field

from ..mail import MailError, MailItem, MailNotSignedIn
from ..shop import buyers
from ..shop.listing import Facts
from .platform_rules import (  # noqa: F401
    _MESSAGE,
    _NOT_NEWS,
    _SALE,
    FILE,
    LOOKBACK_DAYS,
    MAX_DRAFTS,
    PENDING_KEEP,
    PLATFORMS,
    SCAN_LIMIT,
    SEEN_KEEP,
    SETTING,
    Kind,
    allowed,
    enabled,
    platform_of,
    platform_system,
    sort,
)
from .platform_spoken import _WORDS, SPOKEN_MAX, _and, _said, _word, spoken  # noqa: F401
from .platform_store import _LOCK, PlatformStore, _empty  # noqa: F401

log = logging.getLogger(__name__)

_URL = re.compile(r"(?i)\b(?:https?://|www\.)\S+")
_SPACES = re.compile(r"[ \t]+")


# ---------------------------------------------------------------- one run


@dataclass
class CheckResult:
    messages: dict[str, int] = field(default_factory=dict)
    sales: dict[str, int] = field(default_factory=dict)
    drafts: dict[str, int] = field(default_factory=dict)

    def line(self) -> str:
        """"2 messages, 1 sale, 2 reply drafts", or "nothing new on the new platforms"."""
        parts = [_count(sum(d.values()), one, many) for d, one, many in (
            (self.messages, "message", "messages"), (self.sales, "sale", "sales"),
            (self.drafts, "reply draft", "reply drafts"))]
        said = [p for p in parts if not p.startswith("0 ")]
        return ", ".join(said) if said else "nothing new on the new platforms"

    def ok_summary(self) -> str:
        """"3 reply drafts to paste on Payhip and Redbubble": platform names and counts only."""
        n = sum(self.drafts.values())
        names = [PLATFORMS[k][1] for k in PLATFORMS if self.drafts.get(k)]
        return f"{_count(n, 'reply draft', 'reply drafts')} to paste on {_and(names)}"


def _count(n: int, one: str, many: str) -> str:
    return f"{n} {one if n == 1 else many}"


def _clean_reply(body: str) -> str:
    lines = (_SPACES.sub(" ", _URL.sub("", line)).strip() for line in body.splitlines())
    return "\n".join(line for line in lines if line)


async def check(mail, store: PlatformStore, generate: buyers.Generate | None, today: dt.date,
                platforms: list[str], timeout: float = buyers.DRAFT_TIMEOUT) -> CheckResult:
    """Count the new platform mail and save a reply draft for each new message (at most MAX_DRAFTS).

    Raises MailError if the mailbox can't be read. A draft that can't be saved is logged by type and tried
    again on the next run; MailNotSignedIn always goes up."""
    box = buyers.narrow(mail)  # unread, read and save_draft only: nothing here can send
    _, items = await box.unread(SCAN_LIMIT, since=today - dt.timedelta(days=LOOKBACK_DAYS))
    result = CheckResult()
    drafted = 0
    for item in items:
        platform = platform_of(item.sender_address)
        if platform is None or platform not in platforms:
            continue
        if await _to_thread(store.seen, item.id):
            continue
        kind = sort(item)
        if kind == "message":
            if not await _to_thread(store.pending, item.id):
                result.messages[platform] = result.messages.get(platform, 0) + 1
                await _to_thread(store.mark, today, item.id, platform, kind)
            if drafted >= MAX_DRAFTS:
                continue
            drafted += 1  # tries, not successes: a mailbox that won't save drafts still costs one Claude call each
            try:
                await _draft(box, item, platform, generate, timeout)
            except MailNotSignedIn:
                raise
            except MailError as exc:
                log.warning("A platform reply draft wasn't saved (%s); trying again next check.", type(exc).__name__)
                continue
            result.drafts[platform] = result.drafts.get(platform, 0) + 1
            await _to_thread(store.mark, today, item.id, platform, kind, True)
        else:
            if kind == "sale":
                result.sales[platform] = result.sales.get(platform, 0) + 1
            await _to_thread(store.mark, today, item.id, platform, kind)
    await _to_thread(store.ran, today)
    return result


async def _draft(box: buyers.Mailbox, item: MailItem, platform: str, generate: buyers.Generate | None,
                 timeout: float) -> None:
    full = await box.read(item.id) or item
    text = buyers.strip_personal(full.body or full.snippet, name=item.sender, address=item.sender_address)
    name = PLATFORMS[platform][1]
    facts = Facts(id="", title=f"my work on {name}", one_line=f"A buyer or client wrote on {name}.",
                  features=[], price_usd=None)
    system = platform_system(platform)
    body = await buyers.write_body(facts, text, generate, timeout, system=system)
    body = _clean_reply(body) or buyers.template_body(facts)
    subject = item.subject if item.subject.casefold().startswith("re:") else f"Re: {item.subject}"
    await box.save_draft(item.sender_address, subject, buyers.finish(body), item.id)


async def _to_thread(func, *args):
    return await asyncio.to_thread(func, *args)
