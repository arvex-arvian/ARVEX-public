"""The shop skill's sales answers (#865, #1074) and Payhip import (#1084), moved out of `shop.py` (#1745)."""

from __future__ import annotations

import asyncio
import datetime as dt

from ..shop import payhip as ph
from ..shop import sales as sl
from . import SkillContext
from .shop_phrases import (
    ALREADY,
    BAD_PAYHIP_EXPORT,
    LAST_EXPORT,
    NO_PAYHIP_EXPORT,
    NO_PAYHIP_YET,
    NO_SHOP_DATA,
    NONE_CONNECTED,
    NOTHING_NEW_PAYHIP,
    ONE_SHOP_NO_DATA,
    PAUSED,
    PAYHIP_FAILED,
    SALES_FAILED,
    SHOP_NO_DATA,
    SHOP_NOT_CONNECTED,
    _count,
    _money,
    _when,
    log,
)


class SalesMixin:
    """The sales answers and the Payhip import, mixed into ShopSkill (#1745)."""

    async def _sales(self, kind: str, shop: str | None = None) -> str:
        """Gumroad and Leanpub sync when connected. Payhip (#1084) needs no token: its imported sales always count."""
        clients = self._clients()
        if shop is not None:
            if shop not in clients:
                return SHOP_NOT_CONNECTED.format(shop=sl.SHOPS[shop])
            clients = {shop: clients[shop]}
        try:
            results = await self._sync_all(clients) if clients else {}
            for result in results.values():
                if isinstance(result, BaseException) and not isinstance(result, sl.SalesUnavailable):
                    raise result
            offline = [s for s, r in results.items() if isinstance(r, sl.SalesUnavailable)]
            ledger = self._sales_ledger()
            counted = set(clients) | ({sl.PAYHIP} if shop is None else set())
            sales = [s for s in await asyncio.to_thread(ledger.read) if s.source in counted]
            shops = list(clients) + ([sl.PAYHIP] if any(s.source == sl.PAYHIP for s in sales) else [])
            if not shops:
                return NONE_CONNECTED
            synced = {s: await asyncio.to_thread(ledger.synced_at, s) for s in clients}
            now = self.clock()
            if shop is not None:
                return self._shop_line(shop, sales, bool(offline), synced[shop], now)
            if clients and set(offline) == set(clients) and not sales and all(synced[s] is None for s in clients):
                return NO_SHOP_DATA if len(clients) > 1 else SHOP_NO_DATA.format(shop=sl.SHOPS[shops[0]])
            named = shops != [sl.GUMROAD]  # Gumroad alone sounds as it did before #1074
            line = self._sales_line(kind, sales, now, shops if named else None)
            if len(clients) > 1:
                return line + self._stale(offline, synced, now)
            if offline and synced[offline[0]] is not None:
                return f"{line[:-1]}, as of {_when(synced[offline[0]], now)}."
            return line
        except Exception as exc:
            log.warning("Checking sales failed (%s)", type(exc).__name__)  # no traceback: it could carry the token
            return SALES_FAILED

    @staticmethod
    def _sales_line(kind: str, sales: list[sl.Sale], now: dt.datetime, shops: list[str] | None = None) -> str:
        """The answer. `shops` (connected shops, in order) adds which shop the sales were on."""
        ym = now.strftime("%Y-%m")
        if kind == "sales-best":
            best = sl.best_seller(sales, ym)
            if not best:
                return "No sales this month yet."
            where = {s.source for s in sales if s.date.startswith(ym) and s.product == best}
            on = f", on {sl.SHOPS[where.pop()]}" if shops and len(shops) > 1 and len(where) == 1 else ""
            return f"Your best seller this month is {best}{on}."
        if kind == "sales-today":
            when, (n, net) = "today", sl.today(sales, now.date())
            per = {s: sl.today(sales, now.date(), s)[0] for s in shops or ()}
        else:
            when, (n, net) = "this month", sl.month(sales, ym)
            per = {s: sl.month(sales, ym, s)[0] for s in shops or ()}
        if n == 0:
            return f"No sales {when} yet."
        line = f"{_count(n).capitalize()} {'sale' if n == 1 else 'sales'} {when}, {_money(net)} after fees"
        having = [(s, c) for s, c in per.items() if c]
        if len(having) == 1:
            name = sl.SHOPS[having[0][0]]
            line += f", on {name}" if n == 1 else f", both on {name}" if n == 2 else f", all on {name}"
        elif having:
            line += ": " + ", ".join(f"{_count(c)} on {sl.SHOPS[s]}" for s, c in having)
        return line + "."

    @staticmethod
    def _stale(offline: list[str], synced: dict[str, dt.datetime | None], now: dt.datetime) -> str:
        """With two shops: one short sentence each for a shop answered from the ledger or not reached at all."""
        ages = [(s, _when(synced[s], now)) for s in offline if synced[s] is not None]
        unreached = [sl.SHOPS[s] for s in offline if synced[s] is None]
        parts = []
        if len(ages) == 2 and ages[0][1] == ages[1][1]:
            parts.append(f"Both shops as of {ages[0][1]}.")
        elif ages:
            parts.append(", ".join(f"{sl.SHOPS[s]} as of {when}" for s, when in ages) + ".")
        if unreached:
            parts.append(f"I couldn't reach {' or '.join(unreached)}.")
        return "".join(" " + p for p in parts)

    @staticmethod
    def _shop_line(shop: str, sales: list[sl.Sale], offline: bool, synced: dt.datetime | None,
                   now: dt.datetime) -> str:
        """"How are sales on Leanpub?": this month, one shop."""
        name = sl.SHOPS[shop]
        mine = [s for s in sales if s.source == shop]
        if offline and synced is None and not mine:
            return ONE_SHOP_NO_DATA.format(shop=name)
        n, net = sl.month(mine, now.strftime("%Y-%m"))
        if n == 0:
            line = f"No {name} sales this month yet."
        else:
            line = f"{_count(n).capitalize()} {'sale' if n == 1 else 'sales'} on {name} this month, " \
                   f"{_money(net)} after fees."
        if offline and synced is not None:
            return f"{line[:-1]}, as of {_when(synced, now)}."
        return line

    # --- Payhip (#1084): a CSV export, no network ---

    async def _payhip_import(self, ctx: SkillContext) -> str:
        pause = getattr(getattr(ctx.assistant, "brain", None), "pause", None)
        if pause is not None and pause.paused:
            return PAUSED
        if self._importing:
            return ALREADY
        self._importing = True
        try:
            async with self._sync_locks.setdefault(sl.PAYHIP, asyncio.Lock()):  # one import at a time
                added, skipped = await asyncio.to_thread(ph.import_export, self.store, self._sales_ledger())
        except ph.NoExport:
            return NO_PAYHIP_EXPORT
        except ph.BadExport:
            return BAD_PAYHIP_EXPORT
        except Exception as exc:
            log.warning("Importing Payhip sales failed (%s)", type(exc).__name__)  # the type only: no buyer data
            return PAYHIP_FAILED
        finally:
            self._importing = False
        line = NOTHING_NEW_PAYHIP if added == 0 else (
            f"Added {_count(added)} Payhip {'sale' if added == 1 else 'sales'}.")
        if skipped:
            line += f" I skipped {_count(skipped)} {'row' if skipped == 1 else 'rows'} I couldn't use."
        return line

    async def _payhip_sales(self, kind: str) -> str:
        try:
            sales = sl.only(await asyncio.to_thread(self._sales_ledger().read), sl.PAYHIP)
        except Exception as exc:
            log.warning("Checking Payhip sales failed (%s)", type(exc).__name__)
            return SALES_FAILED
        if not sales:
            return NO_PAYHIP_YET
        now = self.clock()
        if kind == "sales-today-payhip":
            n, net = sl.today(sales, now.date())
            when = "today"
        else:
            n, net = sl.month(sales, now.strftime("%Y-%m"))
            when = "this month"
        if n == 0:
            return f"No Payhip sales {when}{LAST_EXPORT}"
        return f"{_count(n).capitalize()} Payhip {'sale' if n == 1 else 'sales'} {when}, {_money(net)} after fees" \
               f"{LAST_EXPORT}"
