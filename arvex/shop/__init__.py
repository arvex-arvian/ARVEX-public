"""The digital-product shop: builds and checks products from `docs/product/shop-ideas.json`.

Design: `docs/design/digital-products.md`. Everything is written under `data/shop/`. The only network code is
`sales.py` (read-only GET to Gumroad); the Claude calls are handed in by `arvex/skills/shop.py`, which
holds the voice commands.

The builders need openpyxl and python-docx, so `product` loads on first use, not when ARVEX starts.
"""

from __future__ import annotations

import importlib
from typing import Any

from .checks import Check, CheckReport
from .ideas import Idea, load_ideas
from .store import ShopStore

_LAZY = ("PRODUCTS", "add_savings_sheet", "check_product", "make_product")

__all__ = ["Check", "CheckReport", "Idea", "ShopStore", "load_ideas", *_LAZY]


def __getattr__(name: str) -> Any:
    if name in _LAZY:
        return getattr(importlib.import_module(".product", __name__), name)
    raise AttributeError(name)
