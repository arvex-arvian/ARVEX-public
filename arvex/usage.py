"""A private ledger of what each brain call cost, per source (#962, plan in docs/design/brain-sources.md).

One JSON line per call in data/usage.jsonl: time, source (`api`, `max` or `free`), job kind (`chat` or
`work`), model, token counts, cost in US dollars and, for Max plan runs, seconds. Only numbers: no
conversation text ever goes in. The file is git-ignored and never sent anywhere. When it passes
`MAX_BYTES` it moves to usage.1.jsonl (the older copy is dropped), so it can't grow without end.

`cost_usd` for `api` is worked out here from the tokens. For `max` it is what Claude Code reported the
run would have cost on the API, so a report can show what the Max plan saved. `free` is always 0.
A write that fails only logs a warning.
"""

from __future__ import annotations

import asyncio
import json
import logging
import threading
from datetime import datetime
from pathlib import Path

from .config import PROJECT_ROOT

# Prices (usage_prices.py) and the sources, totals, reading and shares (usage_totals.py) moved out (#1732);
# imported back so `from arvex.usage import ...` keeps working.
from .usage_prices import (  # noqa: F401
    CACHE_READ,
    CACHE_WRITE,
    MAX_MODEL_CHARS,
    PRICES,
    UNKNOWN_PRICE,
    _count,
    _warned_models,
    api_cost,
    price_of,
)
from .usage_totals import (  # noqa: F401
    API,
    CHAT,
    FREE,
    KINDS,
    MAX,
    PERIOD_NAMES,
    PERIODS,
    SHARE_NAMES,
    SOURCES,
    WORK,
    LedgerReader,
    Summary,
    Totals,
    breakdown,
    period_start,
    public_shares,
    shares_line,
)

log = logging.getLogger(__name__)

DEFAULT_PATH = PROJECT_ROOT / "data" / "usage.jsonl"
MAX_BYTES = 2_000_000  # about 10,000 lines
WRITE_TIMEOUT = 2.0


class UsageLedger(LedgerReader):
    def __init__(self, path: Path = DEFAULT_PATH, max_bytes: int = MAX_BYTES) -> None:
        self.path = path
        self.max_bytes = max_bytes
        self._file_lock = threading.Lock()  # a write that outlived its timeout can't race the next one
        self._pending: set[asyncio.Task] = set()

    @property
    def old_path(self) -> Path:
        return self.path.with_name(self.path.stem + ".1" + self.path.suffix)

    @staticmethod
    def build(*, source: str, kind: str, model: str, input_tokens: int = 0, output_tokens: int = 0,
              cache_read: int = 0, cache_write: int = 0, cost_usd: float | None = None, seconds: float = 0.0,
              now: datetime | None = None) -> dict:
        if source not in SOURCES:
            raise ValueError(f"unknown source {source!r}")
        if kind not in KINDS:
            raise ValueError(f"unknown kind {kind!r}")
        tokens = {"in": _count(input_tokens), "out": _count(output_tokens),
                  "cache_read": _count(cache_read), "cache_write": _count(cache_write)}
        if source == FREE:
            cost = 0.0
        elif cost_usd is None:
            cost = api_cost(model, tokens["in"], tokens["out"], tokens["cache_read"], tokens["cache_write"])
        else:
            cost = max(0.0, float(cost_usd))
        return {
            "time": (now or datetime.now().astimezone()).isoformat(timespec="seconds"),
            "source": source,
            "kind": kind,
            "model": str(model)[:MAX_MODEL_CHARS],
            "tokens": tokens,
            "cost_usd": round(cost, 6),
            "seconds": round(max(0.0, float(seconds)), 1),
        }

    def _write(self, entry: dict) -> None:
        with self._file_lock:
            self.path.parent.mkdir(parents=True, exist_ok=True)
            try:
                if self.path.stat().st_size >= self.max_bytes:
                    self.path.replace(self.old_path)
            except FileNotFoundError:
                pass
            with open(self.path, "a", encoding="utf-8") as f:
                f.write(json.dumps(entry) + "\n")

    async def record(self, **fields) -> bool:
        """Append one line. Never raises and never waits long; returns whether it was written."""
        try:
            entry = self.build(**fields)
            await asyncio.wait_for(asyncio.to_thread(self._write, entry), WRITE_TIMEOUT)
            return True
        except asyncio.CancelledError:
            raise
        except Exception as exc:  # OSError, odd values, a timeout: the reply goes on
            log.warning("Could not write the usage ledger (%s)", type(exc).__name__)
            return False

    async def record_api_usage(self, model: str, usage, kind: str = CHAT) -> bool:
        """Record one Claude API response's `usage` object (attributes may be missing)."""
        if usage is None:
            return False
        return await self.record(
            source=API, kind=kind, model=model,
            input_tokens=getattr(usage, "input_tokens", 0),
            output_tokens=getattr(usage, "output_tokens", 0),
            cache_read=getattr(usage, "cache_read_input_tokens", 0),
            cache_write=getattr(usage, "cache_creation_input_tokens", 0))

    def record_api_usage_soon(self, model: str, usage, kind: str = CHAT) -> None:
        """Like `record_api_usage`, without waiting: the voice reply never waits on the disk."""
        try:
            task = asyncio.get_running_loop().create_task(self.record_api_usage(model, usage, kind))
        except RuntimeError:  # no running loop
            return
        self._pending.add(task)
        task.add_done_callback(self._done)

    def _done(self, task: asyncio.Task) -> None:
        self._pending.discard(task)
        if not task.cancelled() and task.exception() is not None:  # record() catches; this is a last guard
            log.warning("Usage ledger task failed (%s)", type(task.exception()).__name__)

    async def flush(self) -> None:
        """Wait for writes still in flight (at shutdown, and in tests)."""
        if self._pending:
            await asyncio.gather(*list(self._pending), return_exceptions=True)


ledger = UsageLedger()  # the one ARVEX uses; tests make their own


def main(argv: list[str] | None = None) -> int:
    """`python -m arvex.usage --shares [today|week|month]`: the shares-only line for a public report."""
    import argparse

    parser = argparse.ArgumentParser(prog="python -m arvex.usage")
    parser.add_argument("--shares", nargs="?", const="today", choices=PERIODS, required=True)
    args = parser.parse_args(argv)
    print(shares_line(public_shares(ledger.summary(period_start(args.shares)), args.shares)))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
