"""Gig alert emails and pasted gigs (#857): spot the alerts, read the budget and turn the text into a `Gig`.

Gig text is data from strangers: it is only matched against keyword lists here, never followed. Split out of
`gigs.py` (#1738), which still re-exports every public name.
"""

from __future__ import annotations

import datetime as dt
import hashlib
import html
import re
from dataclasses import dataclass

MAX_TEXT = 4000  # characters of a gig kept and scored

# Gig alert senders by domain, and the site name ARVEX says.
SITES = {"upwork.com": "Upwork", "fiverr.com": "Fiverr", "freelancer.com": "Freelancer",
         "peopleperhour.com": "PeoplePerHour", "guru.com": "Guru", "toptal.com": "Toptal"}
_ALERT_SUBJECT = re.compile(r"\b(?:new job|job alert|jobs? (?:for|matching) you|new project|project alert|"
                            r"buyer request|(?:new|matching) briefs?|briefs? (?:for|matching) you|"
                            r"invit(?:ation|ed) to (?:interview|apply)|recommended jobs?)\b", re.I)
# A buyer message alert ("You have a new message", "... sent you a message"), as opposed to a job alert.
_MESSAGE_SUBJECT = re.compile(r"\b(?:new messages?|sent you an? (?:new )?message|messaged you|unread messages?|"
                              r"replied to (?:you|your)|new repl(?:y|ies))\b", re.I)
PPH_DOMAIN = "peopleperhour.com"
_SUBJECT_LEAD = re.compile(r"^(?:(?:re|fwd?):\s*)*(?:new job(?: posted)?|job alert|new project|project alert|"
                           r"recommended job|new contest|contest alert)\s*[:\-–]\s*", re.I)
# Freelancer.com contest alerts, by subject only: the entry is a file, not a bid (#1082). Account mail such as
# "Your contest has ended" and a project alert whose footer mentions contests are not contest alerts.
_CONTEST_SUBJECT = re.compile(r"\b(?:new contests?|contest alert|contests? (?:for|matching) you|"
                              r"recommended contests?)\b", re.I)
_TAGS = re.compile(r"<[^>]+>")
_BREAKS = re.compile(r"<\s*(?:br\s*/?|/p|/div|/li|/tr|/h\d)\s*>", re.I)
_MONEY = r"\$\s?(\d{1,3}(?:,\d{3})+|\d+(?:\.\d+)?)\s?(k)?"
_UPTO = r"(?:\s*(?:-|to|–)\s*" + _MONEY + r")?"  # the top of a range
_UPTO_HOURLY = r"(?:\s*(?:-|to|–)\s*\$?\s?(\d{1,3}(?:,\d{3})+|\d+(?:\.\d+)?)\s?(k)?)?"  # "$15-25/hr": "$" optional
_CURRENCY = r"(?:\s*(?-i:[A-Z]{3})\b)?"  # Freelancer.com writes "$15 - $25 USD per hour"
_HOURLY = re.compile(_MONEY + _UPTO_HOURLY + _CURRENCY + r"\s*(?:/\s*h(?:ou)?r\b|an hour|per hour|hourly)", re.I)
_HOURLY_WORD = re.compile(r"hourly(?: rate)?[^$\n]{0,20}" + _MONEY + _UPTO, re.I)
_FIXED = re.compile(r"(?:budget|fixed[- ]price|fixed)[^$\n]{0,20}" + _MONEY + _UPTO, re.I)
# Any sign that a gig is paid by the hour, so a budget the parser misread can't make it look fixed price.
HOURLY_MARK = re.compile(r"\bhourly\b|\bper hour\b|/\s*h(?:ou)?r\b", re.I)
_ANY_MONEY = re.compile(_MONEY)


@dataclass
class Budget:
    kind: str  # "fixed" or "hourly"
    low: float
    high: float

    def spoken(self) -> str:
        unit = " an hour" if self.kind == "hourly" else ""
        if self.low == self.high:
            return f"{self.low:g} dollars{unit}"
        return f"{self.low:g} to {self.high:g} dollars{unit}"


@dataclass
class Gig:
    id: str
    source: str  # "email" or "paste"
    title: str
    text: str
    site: str = ""
    budget: Budget | None = None
    found: str = ""  # ISO time ARVEX found it
    mail_id: str = ""  # the email it came from, so the same mail is never scored twice
    kind: str = "project"  # "project", or "contest" for a Freelancer.com contest (#1082)


def _money(number: str, k: str | None) -> float:
    value = float(number.replace(",", ""))
    return value * 1000 if k else value


def parse_budget(text: str) -> Budget | None:
    """The budget a gig names: hourly ("$30-$50/hr", "$15 - $25 USD per hour", "Hourly: $25 to $40") or fixed
    ("Budget: $500", "Budget: $250 - $750 USD")."""
    for kind, pattern in (("hourly", _HOURLY), ("hourly", _HOURLY_WORD), ("fixed", _FIXED)):
        found = pattern.search(text)
        if found:
            low = _money(found.group(1), found.group(2))
            high = _money(found.group(3), found.group(4)) if found.group(3) else low
            return Budget(kind, min(low, high), max(low, high))
    return None


def plain(text: str) -> str:
    text = html.unescape(_TAGS.sub(" ", _BREAKS.sub("\n", text or "")))
    lines = (" ".join(line.split()) for line in text.splitlines())
    return "\n".join(line for line in lines if line)[:MAX_TEXT]


def site_of(address: str, name: str = "") -> str:
    """The freelance site an email comes from, by its sender's domain (or display name), else ""."""
    domain = address.rsplit("@", 1)[-1].lower() if "@" in address else ""
    for site_domain, site in SITES.items():
        if domain == site_domain or domain.endswith("." + site_domain):
            return site
    lowered = name.lower()
    return next((site for site in SITES.values() if site.lower() in lowered.split()), "")


def is_gig_alert(item) -> bool:
    """True for an email from a freelance site that looks like a job alert or an invitation, or a Freelancer
    contest alert."""
    site = site_of(item.sender_address, item.sender)
    subject = item.subject or ""
    if site == "Freelancer" and _CONTEST_SUBJECT.search(subject):
        return True
    return bool(site) and bool(_ALERT_SUBJECT.search(subject))


def _from_domain(address: str, domain: str) -> bool:
    found = address.rsplit("@", 1)[-1].strip().rstrip(">").lower() if "@" in address else ""
    return found == domain or found.endswith("." + domain)


def is_pph_message(item) -> bool:
    """True for a PeoplePerHour buyer message alert: sent from peopleperhour.com (or a subdomain, never judged by
    the display name, which anyone can set) with a message-style subject. Job alerts stay with the gig scorer."""
    subject = item.subject or ""
    return (_from_domain(item.sender_address or "", PPH_DOMAIN) and bool(_MESSAGE_SUBJECT.search(subject))
            and not _ALERT_SUBJECT.search(subject))


def gig_id(title: str, text: str) -> str:
    key = " ".join((title + " " + text[:500]).lower().split())
    return hashlib.sha1(key.encode("utf-8"), usedforsecurity=False).hexdigest()[:12]


def gig_from_mail(item, now: dt.datetime) -> Gig:
    title = _SUBJECT_LEAD.sub("", " ".join((item.subject or "").split()))[:120] or "a gig"
    text = plain(item.body or item.snippet or "")
    site = site_of(item.sender_address, item.sender)
    contest = site == "Freelancer" and bool(_CONTEST_SUBJECT.search(item.subject or ""))
    return Gig(gig_id(title, text), "email", title, text, site, parse_budget(text), now.isoformat(timespec="seconds"),
               item.id, "contest" if contest else "project")


def gig_from_paste(text: str, now: dt.datetime) -> Gig:
    """A gig Dilshan pasted or copied: the first line is the title."""
    body = plain(text)
    first = body.splitlines()[0] if body else ""
    title = first[:120] or "a gig"
    site = next((s for s in SITES.values() if re.search(rf"\b{re.escape(s)}\b", body, re.I)), "")
    return Gig(gig_id(title, body), "paste", title, body, site, parse_budget(body), now.isoformat(timespec="seconds"))
