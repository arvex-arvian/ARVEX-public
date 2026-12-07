"""The Gumroad listing text: Claude's draft or the offline template, and `enforce`, the one place every limit is
applied, moved out of `listing.py` (#1744). Only `draft_text` may call out, through the function it is handed.
"""

from __future__ import annotations

import asyncio
import json
import logging
import re

from .listing_model import (
    _KIND_TAGS,
    _KINDS,
    _PAREN,
    _TAG_CHARS,
    AI_NOTE,
    DESC_MAX,
    DESC_MIN,
    DRAFT_TIMEOUT,
    MAX_BULLETS,
    SYSTEM,
    TAG_MAX,
    TAGS_MAX,
    TAGS_MIN,
    TITLE_MAX,
    Facts,
    Generate,
    Listing,
    _cut,
    _squash,
)

log = logging.getLogger("arvex.shop.listing")  # the same logger name as before the split


def _type_tags(f: Facts) -> list[str]:
    idea_type = next((k for k, v in _KINDS.items() if v == f.kind), "")
    return _KIND_TAGS.get(idea_type, [])


def template_text(f: Facts) -> dict:
    """The offline draft: the product's own one-liner, no Claude."""
    intro = (f"{f.one_line} " if f.one_line else "") + (
        "Everything is in one file that you download once and keep. Open it, make it yours and start using it "
        "straight away, with no account to create and no subscription.")
    words = [w for w in _TAG_CHARS.sub(" ", _PAREN.sub("", f.title).lower()).split() if len(w) > 2]
    tags = [*_type_tags(f), *words, "digital download", "windows"]
    return {"title": _PAREN.sub("", f.title) or f.title, "intro": intro, "tags": tags}


def _clean_tags(raw: object) -> list[str]:
    tags: list[str] = []
    for item in raw if isinstance(raw, list) else []:
        tag = " ".join(_TAG_CHARS.sub(" ", item.lower()).split()) if isinstance(item, str) else ""
        if tag and len(tag) <= TAG_MAX and tag not in tags:
            tags.append(tag)
    return tags


def _sentences_to(text: str, limit: int) -> str:
    """The longest run of whole sentences within `limit`; one cut word-wise if even the first is too long."""
    if len(text) <= limit:
        return text
    parts = re.split(r"(?<=[.!?])\s+", text)
    out = ""
    for part in parts:
        trial = f"{out} {part}".strip()
        if len(trial) > limit:
            break
        out = trial
    return out or _cut(text, limit - 1).rstrip(".") + "."


def _bullets(features: list[str]) -> str:
    return "What's inside:\n" + "\n".join(f"- {f}" for f in features[:MAX_BULLETS])


def enforce(raw: dict, f: Facts) -> Listing:
    """Turn a draft (from Claude or the template) into a listing that keeps every limit. Never raises."""
    raw = raw if isinstance(raw, dict) else {}
    fallback = template_text(f)
    title = _cut(_squash(raw.get("title")), TITLE_MAX) or _cut(_squash(f.title), TITLE_MAX) or "Digital product"
    tags = _clean_tags(raw.get("tags"))
    for extra in (_clean_tags(fallback["tags"]), ["digital download", "windows", "download"]):
        for tag in extra:
            if len(tags) >= TAGS_MIN:
                break
            if tag not in tags:
                tags.append(tag)
    tags = tags[:TAGS_MAX]

    features = [x for x in f.features if x][:MAX_BULLETS]
    tail = "\n\n" + (_bullets(features) + "\n\n" if features else "") + AI_NOTE
    intro = _squash(raw.get("intro")) or _squash(fallback["intro"])
    if len(intro) + len(tail) > DESC_MAX:
        intro = _sentences_to(intro, DESC_MAX - len(tail))
    if len(intro) + len(tail) < DESC_MIN:
        extra = _squash(fallback["intro"])
        intro = _sentences_to(f"{intro} {extra}".strip(), DESC_MAX - len(tail))
    description = intro + tail
    if len(description) < DESC_MIN:  # still short (a product with no facts at all): say what we do know
        pad = f" It is a {f.kind.lower()} made for Windows users." if f.kind else ""
        description = (intro + pad + tail)[:DESC_MAX]
    price = f.price_usd if f.price_usd is not None and f.price_usd >= 0 else None
    return Listing(title, description, tags, price, "claude" if raw.get("source") == "claude" else "template")


def _parse_json(text: str) -> dict | None:
    text = text.strip()
    start, end = text.find("{"), text.rfind("}")
    if start < 0 or end <= start:
        return None
    try:
        data = json.loads(text[start:end + 1])
    except ValueError:
        return None
    return data if isinstance(data, dict) else None


async def draft_text(f: Facts, generate: Generate | None, timeout: float = DRAFT_TIMEOUT) -> dict:
    """Claude's draft ({"title", "intro", "tags", "source"}), or the template if there is no client, it
    takes longer than `timeout`, it fails, or its reply is not JSON. Feed the result to `enforce`."""
    if generate is not None:
        facts = {"product": f.title, "format": f.kind.lower(), "summary": f.one_line, "features": f.features}
        try:
            reply = await asyncio.wait_for(generate(SYSTEM, json.dumps(facts)), timeout)
            data = _parse_json(reply if isinstance(reply, str) else "")
        except asyncio.CancelledError:
            raise
        except Exception as exc:
            log.warning("The listing draft failed (%s); using the template", type(exc).__name__)
            data = None
        if data is not None:
            return {"title": data.get("title"), "intro": data.get("intro"), "tags": data.get("tags"),
                    "source": "claude"}
    return {**template_text(f), "source": "template"}
