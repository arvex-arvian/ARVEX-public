"""The shop ideas Dilshan can pick from. Read-only: ARVEX never rewrites the tracked file."""

from __future__ import annotations

import json
from dataclasses import dataclass
from pathlib import Path

from ..config import PROJECT_ROOT

IDEAS_PATH = PROJECT_ROOT / "docs" / "product" / "shop-ideas.json"

BUDGET_ID = "excel-budget-planner"
GUIDE_ID = "build-your-own-ai-assistant-guide"
SPOKEN = {BUDGET_ID: "budget planner", GUIDE_ID: "AI assistant guide"}  # the ideas that have a builder


@dataclass(frozen=True)
class Idea:
    id: str
    title: str
    type: str
    one_line: str = ""
    price_usd: float | None = None


def load_ideas(path: Path = IDEAS_PATH) -> list[Idea]:
    """The ideas in the file, or an empty list if it is missing or unreadable."""
    try:
        raw = json.loads(Path(path).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return []
    ideas: list[Idea] = []
    for item in raw if isinstance(raw, list) else []:
        if isinstance(item, dict) and isinstance(item.get("id"), str) and isinstance(item.get("title"), str):
            price = item.get("price_usd")
            ok = isinstance(price, (int, float)) and not isinstance(price, bool) and price >= 0
            ideas.append(Idea(item["id"], item["title"], str(item.get("type", "")), str(item.get("one_line", "")),
                              float(price) if ok else None))
    return ideas
