"""The shop skill's listing commands (#864): write, show, hide and read, moved out of `shop.py` (#1745)."""

from __future__ import annotations

import asyncio
import secrets

from ..jobs import TooManyJobs
from ..pause import ToolsPaused
from ..shop import listing as lst
from ..shop.ideas import SPOKEN
from . import SkillContext
from .shop_phrases import (
    _NUMBERS,
    _PAREN,
    ALREADY,
    BUSY,
    LISTING_CUTOFF,
    NO_JOBS,
    NOTHING_TO_LIST,
    PAUSED,
    PLAIN_TEMPLATE,
    UNKNOWN_PRODUCT,
    _first_sentence,
    _plain,
    _score,
    log,
)


class ListingMixin:
    """The listing commands, mixed into ShopSkill (#1745)."""

    # --- the listing (#864) ---

    def _spoken(self, id: str) -> str:
        idea = next((i for i in self.ideas if i.id == id), None)
        return SPOKEN.get(id) or (_PAREN.sub("", idea.title).strip().lower() if idea else id.replace("-", " "))

    def _named(self, query: str) -> str | None:
        """The idea id that a spoken product name is closest to, or None."""
        scored = [(_score(query, i), i.id) for i in self.ideas]
        best = max(scored, key=lambda s: s[0], default=None)
        return best[1] if best is not None and best[0] >= LISTING_CUTOFF else None

    async def _listing(self, ctx: SkillContext, kind: str, query: str | None) -> str:
        hub = ctx.hub or self._hub
        if kind == "hide":
            return self._hide(hub)
        if kind == "toggle" and getattr(hub, "shop_view", None):
            return self._hide(hub)
        if kind == "write":
            if query:
                id = self._named(_plain(query))
                if id is None:
                    return UNKNOWN_PRODUCT
            else:
                id = await asyncio.to_thread(lst.latest_product, self.store)
            if id is None:
                return NOTHING_TO_LIST
            return await self._start_listing(ctx, id)
        id = await asyncio.to_thread(lst.latest_product, self.store, True)  # show, toggle, read: the one with a listing
        if id is None:
            made = await asyncio.to_thread(lst.latest_product, self.store)
            if made is None:
                return NOTHING_TO_LIST
            return f"There's no listing for the {self._spoken(made)} yet. Say 'write the listing' first."
        if kind == "read":
            data = await asyncio.to_thread(lst.read_listing, id, self.store)
            if data is None:
                return f"There's no listing for the {self._spoken(id)} yet. Say 'write the listing' first."
            return f"{data['title']}. {_first_sentence(data['description'])}"
        return self._show(ctx, id, (await asyncio.to_thread(lst.read_listing, id, self.store) or {}).get("title", ""))

    def _hide(self, hub) -> str:
        if getattr(hub, "shop_view", None) is None:
            return "The covers aren't on the screen."
        hub.shop_view = hub.shop_dir = hub.shop_root = None
        return "Done."

    def _show(self, ctx: SkillContext, id: str, title: str) -> str:
        """Put the three images on the first side screen; if there is none, say where the folder is."""
        hub = ctx.hub or self._hub
        screens = getattr(ctx.assistant, "screens", None)
        black = getattr(getattr(screens, "plan", None), "black", ())
        if hub is None or not getattr(screens, "on", False) or not black:
            return f"They're in {self._words(id)}."
        hub.shop_dir, hub.shop_root = self.store.product_dir(id) / lst.FOLDER, self.store.root
        hub.shop_view = {"screen": black[0].number, "title": title or self._spoken(id), "v": secrets.token_hex(4),
                         "images": list(lst.IMAGES)}
        return "Here are the covers."

    def _words(self, id: str) -> str:
        return f"data, shop, {id.replace('-', ' ')}, listing"

    async def _start_listing(self, ctx: SkillContext, id: str) -> str:
        label = self._spoken(id)
        if self.store.read_state(id).get("status") != "checked":
            return f"The {label} hasn't passed its checks yet."
        jobs = getattr(ctx.assistant, "jobs", None)
        if jobs is None:
            return NO_JOBS
        job = f"{label} listing"
        if any(j.label == job for j in jobs.running()):
            return ALREADY

        async def work() -> None:
            await self._write_listing(ctx, id, label)

        try:
            jobs.start_task(job, work)
        except ToolsPaused:
            return PAUSED
        except TooManyJobs:
            return BUSY
        return f"Writing the listing for the {label}."

    async def _write_listing(self, ctx: SkillContext, id: str, label: str) -> None:
        """The job: facts, draft (template if Claude fails), limits, files, covers. Announces how it went."""
        try:
            facts = await asyncio.to_thread(lst.product_facts, id, self.store, self.ideas)
            raw = await lst.draft_text(facts, self.generate or self._brain_generate(ctx),
                                       self._draft_timeout(lst.DRAFT_TIMEOUT))
            listing = lst.enforce(raw, facts)

            def covers(folder) -> None:
                from ..shop.covers import make_covers

                make_covers(listing, facts, folder)

            await asyncio.to_thread(lst.write_listing, id, self.store, listing, covers)
            shown = self._show(ctx, id, listing.title) == "Here are the covers."
            said = f"Listing's ready: {label[0].upper() + label[1:]}, {_NUMBERS[len(listing.tags)]} tags. " + (
                "Covers are on the side screen." if shown else f"The covers are in {self._words(id)}.")
            if listing.source != "claude":
                said += PLAIN_TEMPLATE
        except Exception:
            log.warning("Writing the listing for %s failed", id, exc_info=True)
            said = f"I couldn't write the listing for the {label}."
        if ctx.notifier is not None:
            await ctx.notifier.notify(said)
