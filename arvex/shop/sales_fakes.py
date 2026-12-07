"""Shop sales: the fake shop clients for tests, moved out of `sales.py` (#1744)."""

from __future__ import annotations

import asyncio
import datetime as dt

from .sales_model import GUMROAD, LEANPUB, Buyer, Sale


class FakeGumroad:
    """For tests. `error` makes every call fail; `calls` records the `after` dates asked for."""

    source = GUMROAD

    def __init__(self, sales: list[Sale] | None = None, buyers: list[Buyer] | None = None,
                 error: Exception | None = None, delay: float = 0.0) -> None:
        self._sales = list(sales or [])
        self._buyers = list(buyers or [])
        self.error = error
        self.delay = delay
        self.calls: list[dt.date] = []

    async def sales(self, after: dt.date, known: frozenset[str] = frozenset(),
                    first: bool = False) -> tuple[list[Sale], list[Buyer]]:
        self.calls.append(after)
        if self.delay:
            await asyncio.sleep(self.delay)
        if self.error:
            raise self.error
        return list(self._sales), list(self._buyers)


class FakeLeanpub(FakeGumroad):
    """For tests, like FakeGumroad, with no buyers. `known` and `first` record what each call was told."""

    source = LEANPUB

    def __init__(self, sales: list[Sale] | None = None, error: Exception | None = None, delay: float = 0.0) -> None:
        super().__init__(sales, None, error, delay)
        self.known: list[frozenset[str]] = []
        self.first: list[bool] = []

    async def sales(self, after: dt.date, known: frozenset[str] = frozenset(),
                    first: bool = False) -> tuple[list[Sale], list[Buyer]]:
        self.known.append(known)
        self.first.append(first)
        sold, _ = await super().sales(after, known, first)
        return [s for s in sold if s.id not in known], []
