"""Shop voice commands: "make the budget planner", "add a savings tab" (#863) and the listing (#864).

Making a product runs as a background job (`arvex/jobs.py`), so the reply comes back at once with no
Claude call, and the notifier announces the result. The build itself is `arvex/shop/` (design:
`docs/design/digital-products.md`); it writes only under `data/shop/` and makes no network calls.

Cancelling the job ("cancel the budget planner") only stops the announcement: the build thread still
finishes within seconds and leaves the product in the right state.

The listing ("write the listing", "show me the cover", "read me the listing") is `arvex/shop/listing.py` and
`covers.py`. ARVEX only drafts files in `data/shop/<id>/listing/`; it never opens or posts to Gumroad, and
its one outside call is the Claude draft (the plain template stands in when that fails).

Sales (#865): "any sales today?", "best-selling product?", "how are sales?" sync from Gumroad with one
read-only GET (`arvex/shop/sales.py`) and fall back to `data/shop/sales.jsonl` when it can't be reached.
Leanpub (#1074) is a second read-only shop, synced side by side with Gumroad; "how are sales on Leanpub?"
asks one shop. Shop names are said only when Leanpub is connected, so Gumroad-only replies stay as they were.
"Draft replies to buyers" saves drafts through the mailbox's `save_draft`; ARVEX never sends buyer mail.

Payhip (#1084): "import my Payhip sales" reads the newest CSV export in `data/shop/imports/` into the same ledger
(`arvex/shop/payhip.py`, no network). The sales answers count both shops; "Payhip sales today" counts Payhip only.

The shop check (#1077): "how are the new shops doing?" reads today's counts per site from the autopilot's
`shop_check` file (`arvex/shop/inbox.py`), with no Claude call and no network.

ShopSkill stays here, but its code now lives in the `shop_*` modules next to it (as mixins) and every name that
moved is imported back, so `from arvex.skills.shop import X` still works (#1745).
"""

from __future__ import annotations

import asyncio
import datetime as dt
import difflib  # noqa: F401
import logging  # noqa: F401
import re  # noqa: F401
import secrets  # noqa: F401
from collections.abc import Callable

from .. import workbrain  # noqa: F401
from ..jobs import TooManyJobs  # noqa: F401
from ..mail import MailError  # noqa: F401
from ..pause import ToolsPaused  # noqa: F401
from ..shop import buyers as buy  # noqa: F401
from ..shop import inbox  # noqa: F401
from ..shop import listing as lst
from ..shop import payhip as ph  # noqa: F401
from ..shop import sales as sl
from ..shop.ideas import BUDGET_ID, SPOKEN, Idea, load_ideas  # noqa: F401
from ..shop.store import ShopStore
from ..usage import WORK  # noqa: F401
from ..usage import ledger as usage_ledger  # noqa: F401
from ..vault.redact import REDACTOR  # noqa: F401
from . import Skill, SkillContext, env_str  # noqa: F401
from .shop_buyers import BuyersMixin
from .shop_commands import CommandsMixin
from .shop_listing import ListingMixin
from .shop_make import MakeMixin
from .shop_phrases import (  # noqa: F401
    _BEST,
    _COVERS,
    _FILLER,
    _HIDE,
    _HOW,
    _MAKE,
    _NUMBERS,
    _ON_SHOP,
    _PAREN,
    _PAYHIP,
    _PAYHIP_HOW,
    _PAYHIP_IMPORT,
    _PAYHIP_TODAY,
    _PRODUCT_WORD,
    _READ,
    _REPLIES,
    _SALES_TODAY,
    _SAVINGS,
    _SHOW,
    _SITE_MAIL,
    _TALLY,
    _TOGGLE,
    _WRITE,
    ALREADY,
    BAD_PAYHIP_EXPORT,
    BUSY,
    CAN_MAKE,
    CHECKING,
    CUTOFF,
    DRAFTS_FAILED,
    LAST_EXPORT,
    LEANPUB_NOT_CONNECTED,
    LISTING_CUTOFF,
    LISTING_MAX_TOKENS,
    MAIL_FAILED,
    NEAR,
    NO_BUYER_MAIL,
    NO_GUMROAD_FOR_MAIL,
    NO_JOBS,
    NO_MAIL,
    NO_PAYHIP_EXPORT,
    NO_PAYHIP_YET,
    NO_SALES_DATA,
    NO_SHOP_DATA,
    NONE_CONNECTED,
    NOT_CONNECTED,
    NOT_MADE,
    NOTHING_NEW_PAYHIP,
    NOTHING_TO_LIST,
    ONE_SHOP_NO_DATA,
    ONLY_COUNTS,
    PAUSED,
    PAYHIP_FAILED,
    PLAIN_TEMPLATE,
    SALES_FAILED,
    SAVINGS_FAILED,
    SAVINGS_WAIT,
    SHOP_NO_DATA,
    SHOP_NOT_CONNECTED,
    UNKNOWN_PRODUCT,
    _count,
    _first_sentence,
    _money,
    _plain,
    _score,
    _when,
    log,
)
from .shop_sales import SalesMixin
from .shop_sync import SyncMixin


class ShopSkill(CommandsMixin, ListingMixin, MakeMixin, SyncMixin, SalesMixin, BuyersMixin, Skill):
    name = "shop"

    def __init__(self, store: ShopStore | None = None, ideas: list[Idea] | None = None,
                 generate: lst.Generate | None = None, gumroad: sl.Sales | None = None, mail=None,
                 clock: Callable[[], dt.datetime] = dt.datetime.now, leanpub: sl.Sales | None = None) -> None:
        self.store = store
        self.ideas: list[Idea] = ideas if ideas is not None else []
        self._preset = ideas is not None
        self.generate = generate  # tests give a fake; otherwise the brain's client is used
        self._hub = None
        self.gumroad = gumroad  # tests give a fake; otherwise HttpGumroad with the env token
        self.leanpub = leanpub  # tests give a fake; otherwise HttpLeanpub with the env key and slug
        self._http_leanpub: tuple[tuple[str, str], sl.HttpLeanpub] | None = None  # kept: it remembers key-in-URL
        self.mail = mail
        self.clock = clock  # naive local time: "today" is the date on this PC
        self._sync_locks: dict[str, asyncio.Lock] = {}  # one per shop
        self._replies_lock = asyncio.Lock()
        self._ledger: sl.SalesLedger | None = None
        self._importing = False

    def setup(self, ctx: SkillContext) -> bool:
        if self.store is None:
            self.store = ShopStore()
        if not self._preset:
            self.ideas = load_ideas()  # once, here: match() may do no I/O
        self._hub = ctx.hub
        return True
