"""What a Claude API call costs, from its token counts: moved out of `usage.py` (#1732).

`arvex.usage` imports every name here back, so `from arvex.usage import api_cost` still works.
"""

from __future__ import annotations

import logging

log = logging.getLogger("arvex.usage")  # moved code keeps logging under its old name

MAX_MODEL_CHARS = 60

# US dollars per million tokens: (input, output). Cache reads cost a tenth of input, cache writes
# 1.25 times. Checked against the Claude API price list on 2026-10-27; update here only.
PRICES: dict[str, tuple[float, float]] = {
    "claude-fable-5-1": (10.0, 50.0),
    "claude-opus-5-5": (4.0, 20.0),
    "claude-sonnet-5-5": (2.0, 10.0),
    "claude-haiku-5-5": (0.10, 0.50),
}
UNKNOWN_PRICE = PRICES["claude-opus-5-5"]  # an unknown model is counted high rather than free
CACHE_READ = 0.1
CACHE_WRITE = 1.25
# Server-side web search and fetch are billed per use on top of tokens and aren't in these figures.

_warned_models: set[str] = set()


def price_of(model: str) -> tuple[float, float]:
    """(input, output) price for `model`: an exact match, else the longest known ID it starts with
    (so a dated name like claude-sonnet-5-5-20261001 is priced as Sonnet 5.5)."""
    if model in PRICES:
        return PRICES[model]
    known = [m for m in PRICES if model.startswith(m + "-")]
    if known:
        return PRICES[max(known, key=len)]
    if model not in _warned_models:
        _warned_models.add(model)
        log.info("No price for model %s; counting it at Opus rates", model[:MAX_MODEL_CHARS])
    return UNKNOWN_PRICE


def _count(value) -> int:
    """A token count from the API, or 0 when it's missing or odd."""
    return value if isinstance(value, int) and not isinstance(value, bool) and value > 0 else 0


def api_cost(model: str, input_tokens: int = 0, output_tokens: int = 0,
             cache_read: int = 0, cache_write: int = 0) -> float:
    """What a Claude API call cost in US dollars, from its token counts."""
    price_in, price_out = price_of(model)
    per_in = price_in / 1_000_000
    return (input_tokens * per_in + cache_read * per_in * CACHE_READ + cache_write * per_in * CACHE_WRITE
            + output_tokens * price_out / 1_000_000)
