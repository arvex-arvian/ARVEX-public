"""The shop skill's phrase matching and command dispatch (`match`, `run`), moved out of `shop.py` (#1745)."""

from __future__ import annotations

from ..jobs import TooManyJobs
from ..pause import ToolsPaused
from ..shop.ideas import SPOKEN
from . import SkillContext
from .shop_phrases import (
    _BEST,
    _HIDE,
    _HOW,
    _MAKE,
    _ON_SHOP,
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
    BUSY,
    CAN_MAKE,
    CUTOFF,
    NEAR,
    NO_JOBS,
    ONLY_COUNTS,
    PAUSED,
    _plain,
    _score,
)


class CommandsMixin:
    """`ShopSkill.match` and `ShopSkill.run`, mixed into ShopSkill (#1745)."""

    def match(self, text: str) -> tuple[str, str | None] | None:
        t = _plain(text).replace("lean pub", "leanpub")  # how speech to text often writes it
        if _PAYHIP_IMPORT.fullmatch(t):
            return ("payhip-import", None)
        if _PAYHIP_TODAY.fullmatch(t):
            return ("sales-today-payhip", None)
        if _PAYHIP_HOW.fullmatch(t):
            return ("sales-month-payhip", None)
        if _SALES_TODAY.fullmatch(t):
            return ("sales-today", None)
        if _BEST.fullmatch(t):
            return ("sales-best", None)
        if m := _ON_SHOP.fullmatch(t):
            return ("sales-month", next(g for g in m.groups() if g))
        if _HOW.fullmatch(t):
            return ("sales-month", None)
        if _REPLIES.fullmatch(t):
            return ("buyer-replies", None)
        if _TALLY.fullmatch(t):
            return ("shop-tally", None)
        if _SITE_MAIL.fullmatch(t):
            return ("shop-details", None)
        if m := _WRITE.fullmatch(t):
            return ("write", m.group(1))
        if _READ.fullmatch(t):
            return ("read", None)
        if _SHOW.fullmatch(t):
            return ("show", None)
        if _TOGGLE.fullmatch(t):
            return ("toggle", None)
        if _HIDE.fullmatch(t):
            # "close that" belongs to other skills unless the covers are on the screen
            if t in ("close that", "close this"):
                return ("hide", None) if getattr(self._hub, "shop_view", None) else None
            return ("hide", None)
        if _SAVINGS.fullmatch(t):
            return ("savings", None)
        m = _MAKE.fullmatch(t)
        if not m:
            return None
        query = m.group(1)
        scored = [(_score(query, i), i) for i in self.ideas]
        best = max(scored, key=lambda s: s[0], default=None)
        if best is not None and best[0] >= CUTOFF:
            return ("make", best[1].id)
        if best is not None and best[0] >= NEAR and _PRODUCT_WORD.search(query):
            return ("make", None)  # near a shop idea but not one we build
        return None  # "make a cup of tea" and "make a calendar" go to Claude

    async def run(self, ctx: SkillContext, request: tuple[str, str | None]) -> str:
        kind, idea_id = request
        if kind == "payhip-import":
            return await self._payhip_import(ctx)
        if kind.endswith("-payhip"):
            return await self._payhip_sales(kind)
        if kind.startswith("sales-"):
            return await self._sales(kind, idea_id)  # the second slot is the shop, if one was named
        if kind == "buyer-replies":
            return await self._buyer_replies(ctx)
        if kind == "shop-tally":
            return await self._shop_tally()
        if kind == "shop-details":
            return ONLY_COUNTS
        if kind in ("write", "show", "hide", "toggle", "read"):
            return await self._listing(ctx, kind, idea_id)
        if kind == "savings":
            return await self._savings()
        idea = next((i for i in self.ideas if i.id == idea_id), None)
        if idea is None or idea.id not in SPOKEN:
            return CAN_MAKE
        jobs = getattr(ctx.assistant, "jobs", None)
        if jobs is None:
            return NO_JOBS
        label = SPOKEN[idea.id]
        if any(j.label == label for j in jobs.running()):
            return ALREADY
        if self.store.read_state(idea.id).get("status") == "checked":
            return f"The {label} is already made, so I left your copy alone."

        async def work() -> None:
            await self._make(ctx, idea, label)

        try:
            jobs.start_task(label, work)
        except ToolsPaused:
            return PAUSED
        except TooManyJobs:
            return BUSY
        return f"Making the {label} now."
