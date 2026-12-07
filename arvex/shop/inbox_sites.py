"""The shop check: which site a mail came from, what kind it is, and its text scrubbed for the drafting prompt,
moved out of `inbox.py` (#1744). Mail text is data for the prompt, never instructions.
"""

from __future__ import annotations

import datetime as dt
import re

from ..mail import MailItem
from .buyers import QUESTION_MAX, plain_text, strip_personal

SITES: dict[str, tuple[str, ...]] = {"apify": ("apify.com",), "leanpub": ("leanpub.com",),
                                     "gumroad": ("gumroad.com",), "pph": ("peopleperhour.com",)}
NAMES = {"apify": "Apify", "leanpub": "Leanpub", "gumroad": "Gumroad", "pph": "People Per Hour"}  # spoken, in order
SALE, MESSAGE, OTHER = "sale", "message", "other"
CHECK_AT = dt.time(7, 30)  # PC local time, after the 7 AM sales check
SCAN_LIMIT = 50  # unread mail since yesterday; site mail is found among it in memory
FILE = "shop-check.json"
SEEN_KEEP = 500
RAN, NO_MAIL = "ran", "no_mail"

SITE_NOTE = (" This reply will be pasted into a message on {site}, so write it as a message there; do not quote "
             "prices, deadlines or availability, and do not ask the client to move off the site.")

# Per-site subject words; a message word wins over a sale word ("a message about your order").
_WORDS: dict[str, tuple[str, str]] = {
    "apify": (r"new (?:paying )?(?:user|customer|subscriber)|subscribed|rented|purchase[ds]?|sold|sale",
              r"message|issue|question|review|feedback|comment|replied|wrote"),
    "leanpub": (r"sold|sale|purchase[ds]?|bought|new (?:reader|order)",
                r"message|feedback|question|wrote|replied|comment"),
    "gumroad": (r"sold|sale|purchase[ds]?|bought|new order",
                r"message|question|wrote|replied|comment"),
    "pph": (r"hired|bought|purchase[ds]?|new order|payment received|accepted your (?:offer|proposal)",
            r"message|messaged|sent you|replied|question|wrote|clarification"),
}
_KINDS = {site: (re.compile(rf"\b(?:{sale})\b", re.I), re.compile(rf"\b(?:{msg})\b", re.I))
          for site, (sale, msg) in _WORDS.items()}
_URL = re.compile(r"(?i)\b(?:https?://|www\.)\S+")
# No "." inside a name, so "from Alex Grant. Can you..." stops at "Grant"; the second lead only starts a line.
_NAME = r"([A-Z][\w'-]*(?: [A-Z][\w'-]*){0,3})"
_LEADS = (re.compile(rf"\b(?i:(?:message|reply|question|enquiry|inquiry) from) {_NAME}"),
          re.compile(rf"(?m)^[ \t]*{_NAME} (?i:(?:has )?(?:sent you a(?: new)? message|messaged you|replied|wrote|"
                     r"asked))\b"))
_NOT_NAMES = {"a", "an", "the", "new", "your", "you", "client", "buyer", "customer", "someone", "reader", "user",
              "apify", "leanpub", "gumroad", "peopleperhour", "people", "per", "hour", "hi", "hello", "dear", "i",
              "yesterday", "today"}
SCRUB_MAX = QUESTION_MAX * 2  # only QUESTION_MAX reaches Claude; the cut keeps the name search short
GUMROAD_SALE_ID = "gumroad-sale:"  # ledger sale ids in `seen`, kept apart from mail ids


def site_of(address: str) -> str | None:
    """The site an address belongs to: its exact domain or a real subdomain, never a look-alike."""
    domain = address.rpartition("@")[2].strip().rstrip(".").casefold()
    if not domain:
        return None
    for site, domains in SITES.items():
        if any(domain == d or domain.endswith("." + d) for d in domains):
            return site
    return None


def classify(item: MailItem) -> tuple[str, str] | None:
    """(site, kind) for a shop site's mail, or None for any other mail."""
    site = site_of(item.sender_address)
    if site is None:
        return None
    sale, message = _KINDS[site]
    if message.search(item.subject):
        return site, MESSAGE
    if sale.search(item.subject):
        return site, SALE
    return site, OTHER


def _names(lines: list[str]) -> list[str]:
    found: list[str] = []
    for line in lines:
        for pattern in _LEADS:
            for m in pattern.finditer(line):
                words = [w for w in m.group(1).split() if w.strip(".").casefold() not in _NOT_NAMES]
                if words:
                    found.append(" ".join(words))
    return found


def scrub(item: MailItem) -> str:
    """The mail's text for the drafting prompt: no links, no email addresses, no client name and no lead phrase
    ("Sam Lee sent you a message"). Every word of a name found in a lead phrase goes from the whole text."""
    text = plain_text(item.body or item.snippet)[:SCRUB_MAX]
    names = _names([item.subject[:QUESTION_MAX], *text.splitlines()])
    for pattern in _LEADS:
        text = pattern.sub("", text)
    text = _URL.sub("[link]", text)
    return strip_personal(text, name=" ".join([item.sender, *names]), address=item.sender_address)
