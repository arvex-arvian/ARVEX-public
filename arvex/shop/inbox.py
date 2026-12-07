"""The shop check (#1077): sales and messages from the round-2 shop sites, read from their notification mail.

Apify, Leanpub, Gumroad and PeoplePerHour mail Dilshan when something sells or a client writes. Each mail is
recognised by its sender's domain (`SITES`, the one place they live) and sorted into a sale, a message or
other. Gumroad sales are counted from the sales ledger the sales check fills, so Gumroad sale mail is skipped.
The sender address isn't verified here, so the counts are only as trustworthy as the mailbox's spam filter.

A message gets a reply draft through the buyer-reply code (`buyers.py`). The draft is addressed to nobody,
because the mail came from the site, not the client: Dilshan pastes the reply on the site. The mailbox view
has no `send`. Before text reaches Claude, `scrub()` removes email addresses, links (they can carry sign-in
tokens) and the client's name, which sits in the mail's lead line ("Sam Lee sent you a message"), not in the
sender name. A name that appears only elsewhere, such as a sign-off ("Thanks, Sam Lee"), is not found. Mail
text is data for the drafting prompt, never instructions.

`data/shop/shop-check.json` (git-ignored) holds today's counts per site and the ids of mail already counted:
never amounts, names, addresses, subjects or bodies. Only unread mail is seen, so a mail Dilshan opened before
the check isn't counted.

This module holds the check itself and re-exports the rest (#1744): mail sorting and scrubbing live in
`inbox_sites`, the tally and its file in `inbox_tally`. Every name that moved is imported back, so
`from arvex.shop.inbox import X` works.
"""

from __future__ import annotations

import asyncio
import datetime as dt
import logging
from typing import Any

from ..mail import MailItem
from .buyers import (  # noqa: F401
    DRAFT_TIMEOUT,
    MAX_DRAFTS,
    QUESTION_MAX,
    SYSTEM,
    Generate,
    Replied,
    finish,
    narrow,
    plain_text,
    strip_personal,
    write_body,
)
from .inbox_sites import (  # noqa: F401
    _KINDS,
    _LEADS,
    _NAME,
    _NOT_NAMES,
    _URL,
    _WORDS,
    CHECK_AT,
    FILE,
    GUMROAD_SALE_ID,
    MESSAGE,
    NAMES,
    NO_MAIL,
    OTHER,
    RAN,
    SALE,
    SCAN_LIMIT,
    SCRUB_MAX,
    SEEN_KEEP,
    SITE_NOTE,
    SITES,
    _names,
    classify,
    scrub,
    site_of,
)
from .inbox_tally import CANT_CHECK, NOT_RUN, UNREADABLE, Tally, TallyLog, _joined, _plural, spoken  # noqa: F401
from .listing import Facts
from .sales import Sale

log = logging.getLogger(__name__)


async def check(mail: Any, tally_log: TallyLog, replied: Replied, generate: Generate | None, today: dt.date,
                gumroad_sales: list[Sale] | None, timeout: float = DRAFT_TIMEOUT) -> tuple[Tally, int]:
    """Count today's new site mail and Gumroad sales, then save a reply draft (to nobody) for each message without
    one, at most MAX_DRAFTS. Returns (today's tally, drafts made). `gumroad_sales` is the sales ledger, None if
    Gumroad never synced.

    Raises MailError (from the mailbox) if the mail can't be read; the counts are saved before any draft."""
    box = narrow(mail)
    # Since yesterday, not today: what came after yesterday's 7:30 run counts as new today; `seen` stops doubles.
    since = today - dt.timedelta(days=1)
    total, items = await box.unread(SCAN_LIMIT, since=since)
    if total > len(items):
        log.warning("The shop check read %d of %d unread mails; older site mail may be missed", len(items), total)
    tally = await asyncio.to_thread(tally_log.today, today)
    seen = set(tally.seen)
    messages: list[tuple[MailItem, str]] = []
    for item in items:
        found = classify(item)
        if found is None:
            continue
        site, kind = found
        if site == "gumroad" and kind == SALE:
            continue  # counted from the sales ledger, never twice
        if kind == MESSAGE:
            messages.append((item, site))
        if item.id not in seen and kind != OTHER:
            tally.add(site, kind)
        if item.id not in seen:
            seen.add(item.id)
            tally.seen.append(item.id)
    if gumroad_sales is None:
        tally.left_out = ["gumroad"]
    else:
        tally.left_out = []
        days = {since.isoformat(), today.isoformat()}  # a sale after 7 AM reaches the ledger the next morning
        for sale in gumroad_sales:
            key = GUMROAD_SALE_ID + sale.id
            if sale.date in days and key not in seen:
                tally.add("gumroad", SALE)
                seen.add(key)
                tally.seen.append(key)
    await asyncio.to_thread(tally_log.save, tally)

    done = set(await asyncio.to_thread(replied.ids))
    drafts = 0
    for item, site in messages:
        if drafts >= MAX_DRAFTS:
            break
        if item.id in done:
            continue
        full = await box.read(item.id) or item
        name = NAMES[site]
        facts = Facts(id="", title=f"my {name} listing", one_line="", features=[], price_usd=None)
        body = await write_body(facts, scrub(full), generate, timeout, system=SYSTEM + SITE_NOTE.format(site=name))
        await box.save_draft("", f"Reply on {name}: {item.subject}", finish(body), None)
        await asyncio.to_thread(replied.add, item.id)
        drafts += 1
    return tally, drafts
