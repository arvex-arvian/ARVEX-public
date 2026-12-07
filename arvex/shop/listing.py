"""The Gumroad listing for a checked product (#864): text, limits and files. ARVEX drafts, Dilshan publishes.

Claude writes only the title, the selling paragraph and the tags. The "What's inside" bullets come from
the product itself (sheet names or guide section titles), so the listing cannot claim a feature the product
lacks. Every limit is applied in `enforce`, nowhere else. Offline, or when Claude fails, a plain template
fills the listing in. Nothing here talks to Gumroad; only `draft_text` may call out, through the function
the caller hands it. Files go into `data/shop/<id>/listing/` and nowhere else.

This module writes and reads the listing files and re-exports the rest (#1744): the limits, records and product
facts live in `listing_model`, the draft text and `enforce` in `listing_draft`. Every name that moved is imported
back, so `from arvex.shop.listing import X` works.
"""

from __future__ import annotations

import json
import os
import shutil
import time
from collections.abc import Callable
from dataclasses import asdict
from pathlib import Path

from .ideas import GUIDE_ID, Idea, load_ideas  # noqa: F401
from .listing_draft import (  # noqa: F401
    _bullets,
    _clean_tags,
    _parse_json,
    _sentences_to,
    _type_tags,
    draft_text,
    enforce,
    log,
    template_text,
)
from .listing_model import (  # noqa: F401
    _CONTROL,
    _KIND_TAGS,
    _KINDS,
    _PAREN,
    _TAG_CHARS,
    AI_NOTE,
    DESC_MAX,
    DESC_MIN,
    DRAFT_TIMEOUT,
    FOLDER,
    IMAGES,
    MAX_BULLETS,
    PUBLISH_STEPS,
    SYSTEM,
    TAG_MAX,
    TAGS_MAX,
    TAGS_MIN,
    TITLE_MAX,
    Facts,
    Generate,
    Listing,
    _cut,
    _features,
    _from_idea,
    _squash,
    product_facts,
)
from .store import ShopStore


def render_md(listing: Listing) -> str:
    price = f"${listing.price_usd:g}" if listing.price_usd is not None else "your choice"
    steps = "\n".join(f"{n}. {s}" for n, s in enumerate(PUBLISH_STEPS, 1))
    return (f"# {listing.title}\n\n## Description\n\n{listing.description}\n\n## Tags\n\n{', '.join(listing.tags)}\n\n"
            f"## Price suggestion\n\n{price}\n\n## How to publish on Gumroad\n\n{steps}\n")


def write_listing(id: str, store: ShopStore, listing: Listing,
                  make_files: Callable[[Path], object] | None = None) -> Path:
    """Write `listing/listing.md` and `listing.json` (and whatever `make_files(folder)` adds) for product `id`.

    Everything is built in a sibling folder and swapped in, so a failure leaves the old listing as it was.
    Only the `listing` folder of this product is touched. Returns that folder.
    """
    product = store.product_dir(id)
    final, fresh, old = product / FOLDER, product / (FOLDER + ".new"), product / (FOLDER + ".old")
    with store.lock:
        for leftover in (fresh, old):
            shutil.rmtree(leftover, ignore_errors=True)
        fresh.mkdir(parents=True)
        try:
            (fresh / "listing.md").write_text(render_md(listing), encoding="utf-8")
            (fresh / "listing.json").write_text(json.dumps(asdict(listing), indent=2), encoding="utf-8")
            if make_files is not None:
                make_files(fresh)
            if final.exists():
                os.replace(final, old)
            try:
                os.replace(fresh, final)
            except OSError:
                if old.exists():
                    os.replace(old, final)  # put the old listing back
                raise
        except BaseException:
            shutil.rmtree(fresh, ignore_errors=True)
            raise
        shutil.rmtree(old, ignore_errors=True)
        store.write_state(id, listed_at=time.strftime("%Y-%m-%dT%H:%M:%S"))
    return final


def read_listing(id: str, store: ShopStore) -> dict | None:
    """`listing.json` of product `id` with a title and a description, or None."""
    try:
        data = json.loads((store.product_dir(id) / FOLDER / "listing.json").read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None
    if isinstance(data, dict) and isinstance(data.get("title"), str) and isinstance(data.get("description"), str):
        return data
    return None


def has_images(id: str, store: ShopStore) -> bool:
    folder = store.product_dir(id) / FOLDER
    return all((folder / name).is_file() for name in IMAGES.values())


def latest_product(store: ShopStore, listed: bool = False) -> str | None:
    """The product made most recently (or, with `listed`, listed most recently), or None. Sync disk reads."""
    best: tuple[str, str] | None = None
    try:
        folders = [p for p in store.root.iterdir() if p.is_dir()]
    except OSError:
        return None
    for folder in folders:
        try:
            state = store.read_state(folder.name)
        except ValueError:
            continue  # not a product id
        stamp = state.get("listed_at") if listed else state.get("made_at")
        if isinstance(stamp, str) and stamp and (not listed or has_images(folder.name, store)):
            if best is None or stamp > best[0]:
                best = (stamp, folder.name)
    return best[1] if best else None
