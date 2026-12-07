"""Checking the niche scan's answer (#975): clean text and links, then the #949 limits in code.

Moved out of `niche.py` (#1735); `from arvex.autopilot.niche import parse` still works.
"""

from __future__ import annotations

import json
import re
from datetime import date, timedelta
from urllib.parse import urlsplit

from .niche_types import (
    _SCRIPT_URL,
    _UNSAFE,
    _URL_BAD,
    ACTIONS,
    EDIT_DAYS,
    FIVERR_MAX_GIGS,
    LIMITS,
    MAX_EVIDENCE,
    MAX_FIT,
    MAX_NAME,
    MAX_NOTE,
    MAX_TITLE,
    MAX_URL,
    NICHES,
    PLATFORMS,
    Decision,
    Niche,
    ScanError,
    ScanInputs,
)


def clean(value: object, limit: int) -> str:
    """Plain text: no control characters, markdown, HTML or script links, one line, at most `limit` characters."""
    if not isinstance(value, str):
        return ""
    text = _SCRIPT_URL.sub(" ", _UNSAFE.sub(" ", value))
    text = " ".join(text.split())
    return text if len(text) <= limit else text[:limit - 1].rstrip() + "…"


def _known_host(host: str, domains: tuple[str, ...]) -> bool:
    """`host` is one of the scan's sites or a subdomain of one (`www.` ignored: upwork.com is Upwork too)."""
    return any(host == base or host.endswith("." + base) for base in (d.removeprefix("www.") for d in domains))


def clean_url(value: object, domains: tuple[str, ...] = LIMITS.domains) -> str:
    """An `https://` link of at most 300 characters on one of `domains`, or ''. A search result or a page can
    name any site; a link elsewhere isn't saved for Dilshan to click."""
    if not isinstance(value, str):
        return ""
    url = value.strip()
    if len(url) > MAX_URL or _URL_BAD.search(url) or not url.lower().startswith("https://"):
        return ""
    try:
        parts = urlsplit(url)
    except ValueError:
        return ""
    if parts.scheme.lower() != "https" or not parts.hostname or parts.netloc.lower() != parts.hostname:
        return ""  # no user name, password or port either
    if not _known_host(parts.hostname, domains):
        return ""
    return url.replace("(", "%28").replace(")", "%29")


def _score(value: object) -> int:
    if isinstance(value, bool) or not isinstance(value, (int, float)) or value != value:
        raise ScanError("score")
    return min(max(int(round(value)), 0), 10)


def _find_json(text: str) -> dict:
    """The last JSON object in the answer that has "niches" (a model may write a sentence around it)."""
    decoder = json.JSONDecoder()
    found = None
    for m in re.finditer(r"\{", text):
        try:
            value, _ = decoder.raw_decode(text, m.start())
        except ValueError:
            continue
        if isinstance(value, dict) and "niches" in value:
            found = value
    if found is None:
        raise ScanError("no JSON")
    return found


def parse(text: str) -> tuple[list[Niche], dict[str, Decision]]:
    """The model's answer, checked: 3 niches (best first) and one decision for each platform."""
    data = _find_json(text)
    raw = data.get("niches")
    if not isinstance(raw, list):
        raise ScanError("niches")
    niches = []
    for item in raw:
        if not isinstance(item, dict):
            continue
        name = clean(item.get("name"), MAX_NAME)
        if not name:
            continue
        evidence = []
        for link in item.get("evidence") or []:
            if isinstance(link, dict) and (url := clean_url(link.get("url"))):
                evidence.append((clean(link.get("title"), MAX_TITLE) or "source", url))
        niches.append(Niche(name, evidence[:MAX_EVIDENCE], clean(item.get("fit"), MAX_FIT), _score(item.get("score"))))
    if len(niches) < NICHES:
        raise ScanError("fewer than 3 niches")
    niches = sorted(niches, key=lambda n: -n.score)[:NICHES]  # stable: the model's order breaks a tie
    raw_decisions = data.get("decisions")
    raw_decisions = raw_decisions if isinstance(raw_decisions, dict) else {}
    decisions = {}
    for platform in PLATFORMS:
        d = raw_decisions.get(platform)
        d = d if isinstance(d, dict) else {}
        action = d.get("action") if d.get("action") in ACTIONS else "no_change"
        target = d.get("gig") if platform == "fiverr" else d.get("product") if platform == "gumroad" else ""
        decisions[platform] = Decision(action, clean(d.get("note"), MAX_NOTE), clean(target, MAX_NAME))
    return niches, decisions


def _match(name: str, options: list[str]) -> str:
    """The option `name` names (case and spacing ignored), or ''."""
    key = " ".join(name.lower().split())
    return next((o for o in options if " ".join(o.lower().split()) == key), "")


def apply_rules(decisions: dict[str, Decision], inputs: ScanInputs, today: date) -> dict[str, Decision]:
    """The #949 limits, in code: the model is asked to follow them, and this makes sure."""
    fiverr = decisions["fiverr"]
    if fiverr.action == "add" and len(inputs.live_gigs) >= FIVERR_MAX_GIGS:
        fiverr = Decision("swap_candidate", fiverr.note, fiverr.target)  # never an 8th gig: swap one instead
    if fiverr.action in ("edit", "swap_candidate"):
        gig = _match(fiverr.target, inputs.live_gigs)
        if fiverr.action == "edit" and not gig:
            fiverr = Decision("no_change", fiverr.note)
        else:
            fiverr = Decision(fiverr.action, fiverr.note, gig)
    else:
        fiverr = Decision(fiverr.action, fiverr.note)
    if fiverr.action == "edit":
        last = inputs.edited.get(fiverr.target.lower())
        if last is not None and today < last + timedelta(days=EDIT_DAYS):
            until = last + timedelta(days=EDIT_DAYS)
            fiverr = Decision("no_change", f"no change before {_day(until)}, the gig was last edited on {_day(last)}.")
    gumroad = decisions["gumroad"]
    if gumroad.action == "add":
        product = _match(gumroad.target, inputs.finished_products)
        if not product:
            product = next((p for p in inputs.finished_products if p.lower() in gumroad.note.lower()), "")
        gumroad = Decision("add", gumroad.note, product) if product else Decision(
            "no_change", "only finished products go on Gumroad.")
    else:
        gumroad = Decision(gumroad.action, gumroad.note)
    upwork = Decision(decisions["upwork"].action, decisions["upwork"].note)
    return {"fiverr": fiverr, "upwork": upwork, "gumroad": gumroad}


def _day(d: date) -> str:
    return f"{d.day} {d.strftime('%b')}"
