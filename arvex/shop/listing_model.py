"""The Gumroad listing: its limits, the `Facts` and `Listing` records and what the product really is, moved out
of `listing.py` (#1744). The features come from the product itself, so the listing cannot claim one it lacks.
"""

from __future__ import annotations

import re
from collections.abc import Awaitable, Callable
from dataclasses import dataclass

from .ideas import GUIDE_ID, Idea, load_ideas
from .store import ShopStore

TITLE_MAX = 80
DESC_MIN, DESC_MAX = 300, 2000
TAGS_MIN, TAGS_MAX, TAG_MAX = 3, 10, 20
FOLDER = "listing"
IMAGES = {"cover": "cover.png", "thumbnail": "thumbnail.png", "preview": "preview.png"}  # the only names served
DRAFT_TIMEOUT = 12.0
MAX_BULLETS = 12

AI_NOTE = (
    "AI helped make this product and write this listing. Open the file and check it suits you before you rely on it."
)
PUBLISH_STEPS = (
    "Log in to Gumroad yourself and choose New product, then Digital product.",
    "Type the product name and set the price (a suggestion is above).",
    "Upload the file from the product's files folder.",
    "Paste the description from this page into the description box.",
    "Add the tags above.",
    "Upload cover.png as the cover and thumbnail.png as the thumbnail.",
    "Read it all once more, then press Publish.",
)

SYSTEM = (
    "You write Gumroad listing copy for one small digital product. Use only the facts given. "
    'Reply with JSON only: {"title": str, "intro": str, "tags": [str]}. '
    'Title: under 70 characters, says what it is and its format, e.g. "Monthly Budget Planner - Excel Template". '
    "Intro: 2 to 4 short sentences, under 600 characters, talking to the buyer, concrete benefits drawn from the "
    "listed features. No income or savings claims, no reviews, no \"best\" or \"ultimate\", no emojis, no "
    "exclamation marks, no features that aren't listed. Tags: 6 to 8, lower case, each under 20 characters."
)

Generate = Callable[[str, str], Awaitable[str]]  # (system, user) -> text; tests pass a fake


@dataclass(frozen=True)
class Facts:
    id: str
    title: str
    one_line: str
    features: list[str]  # sheet names or guide section titles, as found in the product
    price_usd: float | None
    kind: str = "DIGITAL PRODUCT"  # the label on the cover


@dataclass(frozen=True)
class Listing:
    title: str
    description: str
    tags: list[str]
    price_usd: float | None
    source: str  # "claude" | "template"


_KINDS = {"excel": "EXCEL TEMPLATE", "pdf": "PDF GUIDE", "prompt-pack": "PROMPT PACK", "notion": "NOTION TEMPLATE"}
_KIND_TAGS = {"excel": ["excel", "template"], "pdf": ["pdf", "guide"], "prompt-pack": ["prompts", "ai"],
              "notion": ["notion", "template"]}
_PAREN = re.compile(r"\s*\([^)]*\)")
_CONTROL = re.compile(r"[\x00-\x1f\x7f]")
_TAG_CHARS = re.compile(r"[^a-z0-9 ]")


def _squash(text: object) -> str:
    return " ".join(_CONTROL.sub(" ", text if isinstance(text, str) else "").split())


def _cut(text: str, limit: int) -> str:
    """At most `limit` characters, cut at a word boundary."""
    if len(text) <= limit:
        return text
    head = text[:limit]
    if text[limit] != " " and " " in head:
        head = head.rsplit(" ", 1)[0]
    return head.rstrip(" ,;:-")


def _from_idea(id: str) -> Idea | None:
    return next((i for i in load_ideas() if i.id == id), None)


def _features(id: str, store: ShopStore) -> list[str]:
    if id == GUIDE_ID:
        from . import guide  # the guide is built from this model, so its section titles are the file's

        return [s.title for s in guide.ai_assistant_guide().steps]
    names: list[str] = []
    for path in sorted(store.files_dir(id).glob("*.xlsx")):
        from openpyxl import load_workbook

        wb = load_workbook(path, read_only=True)
        try:
            names += [f"{n} sheet" for n in wb.sheetnames]
        finally:
            wb.close()
    return names


def product_facts(id: str, store: ShopStore, ideas: list[Idea] | None = None) -> Facts:
    """What the product really is. Sync, reads a little from disk: run it in a thread."""
    idea = next((i for i in ideas if i.id == id), None) if ideas is not None else _from_idea(id)
    title = _squash(idea.title if idea else id.replace("-", " ").title())
    return Facts(id=id, title=title, one_line=_squash(idea.one_line) if idea else "",
                 features=[_squash(f) for f in _features(id, store) if _squash(f)],
                 price_usd=idea.price_usd if idea else None,
                 kind=_KINDS.get(idea.type if idea else "", "DIGITAL PRODUCT"))
