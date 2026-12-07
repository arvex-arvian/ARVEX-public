"""The shop skill's shop clients and read-only sales sync (#865, #1074), moved out of `shop.py` (#1745)."""

from __future__ import annotations

import asyncio

from ..shop import sales as sl
from . import env_str
from .shop_phrases import log


class SyncMixin:
    """The shop clients, the sales ledger and the sync, mixed into ShopSkill (#1745)."""

    # --- sales and buyer replies (#865) ---

    def _client(self) -> sl.Sales:
        """Gumroad: the sales questions and the buyer replies. Raises NotConnected."""
        if self.gumroad is not None:
            return self.gumroad
        token = env_str("GUMROAD_ACCESS_TOKEN", "")
        if not token:
            raise sl.NotConnected("no token")
        return sl.HttpGumroad(token)

    def _clients(self) -> dict[str, sl.Sales]:
        """The connected shops, Gumroad first. Leanpub needs a key and a slug that is one path segment."""
        clients: dict[str, sl.Sales] = {}
        try:
            clients[sl.GUMROAD] = self._client()
        except sl.NotConnected:
            pass
        if self.leanpub is not None:
            clients[sl.LEANPUB] = self.leanpub
            return clients
        key, slug = env_str("LEANPUB_API_KEY", "").strip(), env_str("LEANPUB_BOOK_SLUG", "").strip()
        if key and sl.valid_slug(slug):
            if self._http_leanpub is None or self._http_leanpub[0] != (key, slug):
                self._http_leanpub = ((key, slug), sl.HttpLeanpub(key, slug, clock=self.clock))
            clients[sl.LEANPUB] = self._http_leanpub[1]
        return clients

    def _sales_ledger(self) -> sl.SalesLedger:
        if self._ledger is None:
            self._ledger = sl.SalesLedger(self.store)
        return self._ledger

    async def _sync(self, client: sl.Sales) -> int | None:
        """Pull one shop's new sales into the ledger (at most once a minute, within SYNC_TIMEOUT). Returns how
        many were new, or None when it synced under a minute ago. Raises SalesUnavailable."""
        source = getattr(client, "source", sl.GUMROAD)
        ledger = self._sales_ledger()
        async with self._sync_locks.setdefault(source, asyncio.Lock()):  # two questions at once sync once
            now = self.clock()
            last = await asyncio.to_thread(ledger.synced_at, source)
            if last is not None and 0 <= (now - last).total_seconds() < sl.MIN_SYNC_GAP:
                return None
            have = await asyncio.to_thread(ledger.read)
            known = frozenset(s.id for s in have if s.source == source)
            try:
                fresh, _ = await asyncio.wait_for(  # buyers are dropped here
                    client.sales(sl.sync_start(have, now.date(), source), known, last is None), sl.SYNC_TIMEOUT)
            except asyncio.TimeoutError:
                log.warning("%s sync timed out", sl.SHOPS[source])
                raise sl.SalesUnavailable("timed out") from None
            added = await asyncio.to_thread(ledger.add, fresh)
            await asyncio.to_thread(ledger.mark_synced, now, source)
            return added

    async def _sync_all(self, clients: dict[str, sl.Sales]) -> dict[str, int | None | BaseException]:
        """Every shop at once, so one slow or failing shop never holds up the other."""
        results = await asyncio.gather(*(self._sync(c) for c in clients.values()), return_exceptions=True)
        for result in results:
            if isinstance(result, asyncio.CancelledError):
                raise result
        return dict(zip(clients, results, strict=True))

    async def sync_sales(self) -> dict[str, int | None | BaseException]:
        """The read-only sync of every connected shop, for the autopilot's sales check (#974, #1074): per shop,
        how many sales were new, None (synced under a minute ago) or the error. Raises NotConnected."""
        clients = self._clients()
        if not clients:
            raise sl.NotConnected("no shop")
        return await self._sync_all(clients)
