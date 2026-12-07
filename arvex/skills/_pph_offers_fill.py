"""Filling one PeoplePerHour offer in ARVEX's browser window (#1077), page by page.

Only `BrowserSession.fill` types, so every guard in `browser/fields.py` applies (no passwords, codes or tick
boxes). The only button pressed is a plain "Next" (`is_harmless_button`), to reach the form's next page; Publish,
Submit, Upload, "Save and continue" and anything else are left for Dilshan. The offer text comes from the repo's
offers file, never from the page or from Claude. Field labels are guesses until checked on the real form.
Running it as a background job is in `_pph_offers_job.py`.
"""

from __future__ import annotations

import re
from collections.abc import Callable
from dataclasses import dataclass, field
from urllib.parse import urlsplit

from ..browser import BrowserSession
from ..browser.fields import Field, FillReport, find_by_label, is_harmless_button, is_risky_button
from ..browser.page import PageState
from ..freelance.pph_offers import Offer
from ._pph_offers_words import SPOKEN

# The offer's parts and the labels each may have on the form, best guess first.
FIELD_LABELS: dict[str, tuple[str, ...]] = {
    "title": ("offer title", "title"),
    "description": ("offer description", "description", "describe your offer"),
    "deliverables": ("deliverables", "what you will deliver", "what s included"),
    "price": ("offer price", "price"),
    "delivery": ("delivery time", "delivery days", "delivery"),
}
NEXT_BUTTONS = ("next", "next page")  # the only buttons pressed, and only while is_harmless_button agrees
_STEP = re.compile(r"\b(?:continue|next|save|proceed)\b")  # a step button left for Dilshan, named in the line
MAX_PAGES = 5
FILL_SECONDS = 60.0  # the whole fill, every page


def _plain(text: str) -> str:
    return " ".join(re.sub(r"[^\w\s]", " ", str(text or "").lower()).split())


def offer_parts(offer: Offer) -> dict[str, str]:
    return {"title": offer.title, "description": offer.description,
            "deliverables": "\n".join(f"- {d}" for d in offer.deliverables),
            "price": str(offer.price_usd), "delivery": str(offer.delivery_days)}


def has_form(state: PageState) -> bool:
    """The new offer form is on the page: it has a title field."""
    return any(find_by_label(state.fields, label) for label in FIELD_LABELS["title"])


def signed_out(url: str, state: PageState) -> bool:
    """A sign-in page: the address says so, or the page asks for a password."""
    path = urlsplit(url or "").path.lower()
    return bool(re.search(r"log-?in|sign-?in", path)) or any(f.sensitive == "password" for f in state.fields)


def _match(fields: list[Field], keys: list[str]) -> list[tuple[str, str, Field]]:
    """(part, label, field) for each part found on this page, one field per part."""
    used: set[str] = set()
    found = []
    for key in keys:
        for label in FIELD_LABELS[key]:
            f = find_by_label(fields, label)
            if f is not None and f.ref not in used:
                used.add(f.ref)
                found.append((key, label, f))
                break
    return found


@dataclass
class OfferFill:
    filled: set[str] = field(default_factory=set)
    not_found: list[str] = field(default_factory=list)
    skipped: list[str] = field(default_factory=list)
    before: str = ""  # a step button left for Dilshan
    captcha: bool = False
    moved: bool = False
    stopped: bool = False


async def fill_offer(session: BrowserSession, offer: Offer, max_pages: int = MAX_PAGES,
                     stopped: Callable[[], bool] = lambda: False) -> OfferFill:
    """Fill what the form has of `offer`, pressing only Next between pages. `stopped` is asked before every read,
    fill and click: "stop the browser" between pages must end it there, and `session.fill` clears its own flag."""
    remaining = offer_parts(offer)
    result = OfferFill()

    def halt() -> bool:
        result.stopped = result.stopped or stopped()
        return result.stopped

    for _ in range(max_pages):
        if halt():
            return result
        state = await session.read()
        result.captcha |= state.captcha
        found = _match(state.fields, list(remaining))
        keys = {key for key, _, _ in found}
        merged = "description" in keys and "deliverables" in remaining and "deliverables" not in keys
        if merged:  # no deliverables box next to the description: they go under it as bullet lines
            alone, bullets = remaining["description"], remaining.pop("deliverables")
            remaining["description"] += "\n\n" + bullets if bullets else ""
        if found:
            if halt():
                return result
            report: FillReport = await session.fill([(label, remaining[key]) for key, label, _ in found])
            result.moved |= report.url_changed
            if report.stopped:
                result.stopped = True
                return result
            skipped = {title for title, _ in report.skipped}
            for key, _, f in found:
                if f.title in report.filled:
                    result.filled.add(key)
                    remaining.pop(key, None)
                elif f.title in skipped:
                    result.skipped.append(key)
                    remaining.pop(key, None)
            if merged and "description" in result.filled:
                result.filled.add("deliverables")
            elif merged:  # the description didn't go in, so neither did they: report them with it
                result.skipped += ["deliverables"] if "description" in result.skipped else []
                if "description" in remaining:
                    remaining["description"], remaining["deliverables"] = alone, bullets
        if not remaining or state.captcha:
            break
        if halt():
            return result
        state = await session.read()
        button = next((b for b in state.buttons if _plain(b.name) in NEXT_BUTTONS and is_harmless_button(b.name)
                       and not is_risky_button(b.name)), None)
        if button is None:
            step = next((b.name for b in state.buttons if _STEP.search(_plain(b.name))), "")
            result.before = " ".join(step.split())[:40]
            break
        before = (session.page.url if session.page else "", [f.title for f in state.fields])
        if halt():
            return result
        await session.click(button.name)
        if session.off_list:
            break
        if halt():
            return result
        after = await session.read()
        if (session.page.url if session.page else "", [f.title for f in after.fields]) == before:
            break  # Next didn't change the page
    result.not_found = [k for k in SPOKEN if k in remaining and k not in result.skipped]
    return result
