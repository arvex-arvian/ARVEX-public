"""The round-3 platforms (#1090): which mail is theirs, how it is sorted, and which ones the setting turns on.

Moved out of `platforms.py` (#1735); `from arvex.autopilot.platforms import sort` still works.
"""

from __future__ import annotations

import logging
import re
from pathlib import Path
from typing import Literal

from ..freelance.gigs import is_gig_alert
from ..mail import MailItem
from ..shop import buyers

log = logging.getLogger(__name__)

FILE = Path("autopilot") / "platforms.json"  # under the data folder
LOOKBACK_DAYS = 2
SCAN_LIMIT = 50
MAX_DRAFTS = 5  # reply drafts a run; the rest wait for the next run
SEEN_KEEP = 500
PENDING_KEEP = 100

# key -> (sender domain, the name typed in the OK queue, the name ARVEX says)
PLATFORMS = {
    "freelancer": ("freelancer.com", "Freelancer.com", "Freelancer"),
    "legiit": ("legiit.com", "Legiit", "Legiit"),
    "payhip": ("payhip.com", "Payhip", "Payhip"),
    "teepublic": ("teepublic.com", "TeePublic", "TeePublic"),
    "redbubble": ("redbubble.com", "Redbubble", "Redbubble"),
}
SETTING = "ARVEX_PLATFORM_CHECKS"

Kind = Literal["message", "sale", "other"]

_NOT_NEWS = re.compile(r"\b(?:newsletter|digest|tips?|webinar|promo(?:tion)?s?|survey|password|verify|"
                       r"verification|sign[- ]?in|log[- ]?in|security)\b", re.I)
_MESSAGE = re.compile(r"\b(?:new (?:message|inquiry|enquiry|question)s?|messages? from|sent you a (?:new )?message|"
                      r"messaged you|question from|unread messages?|replied to your (?:message|order))\b", re.I)
_SALE = re.compile(r"\b(?:new (?:sale|order|purchase)s?|made (?:a|another|\d+) sales?|you sold|"
                   r"sold (?:a|an|your|\d+)\b|order (?:received|placed|confirmed)|someone (?:bought|purchased)|"
                   r"(?:bought|purchased) (?:your|a copy)|you(?:['’]?ve| have)? been awarded|"
                   r"awarded (?:you|your))", re.I)


def platform_of(sender_address: str) -> str | None:
    """The platform key for a sender address by its domain, else None. "payhip.com.evil.io" and
    "evilpayhip.com" are None."""
    if "@" not in (sender_address or ""):
        return None
    domain = sender_address.rsplit("@", 1)[1].strip().strip(">").lower().rstrip(".")
    for key, (site, _, _) in PLATFORMS.items():
        if domain == site or domain.endswith("." + site):
            return key
    return None


def sort(item: MailItem) -> Kind:
    """A message (someone wrote), a sale (an order or sale notice) or other. Rules only, no Claude. Job
    alerts stay with the gig check."""
    if is_gig_alert(item):
        return "other"
    subject = item.subject or ""
    if _NOT_NEWS.search(subject):
        return "other"
    for text in (subject, item.snippet or ""):
        if _MESSAGE.search(text):
            return "message"
        if _SALE.search(text):
            return "sale"
    return "other"


def allowed(raw: str) -> list[str]:
    """`ARVEX_PLATFORM_CHECKS`: unset or empty is all five, "none" is none. Unknown names are ignored, logged once."""
    raw = raw.strip().lower()
    if not raw:
        return list(PLATFORMS)
    if raw == "none":
        return []
    names = [n.strip().removesuffix(".com") for n in raw.split(",") if n.strip()]
    unknown = [n for n in names if n not in PLATFORMS]
    if unknown:
        log.warning("%s has %d unknown platform name(s); they are ignored.", SETTING, len(unknown))
    return [k for k in PLATFORMS if k in names]


def enabled(raw: str, off: set[str]) -> list[str]:
    """The platforms to check: the setting's list without the ones switched off by voice."""
    return [k for k in allowed(raw) if k not in off]


def platform_system(key: str) -> str:
    return (buyers.SYSTEM + f" This is a message on {PLATFORMS[key][1]}. Do not include links, prices, contact "
            "details or ways to talk off the platform.")
