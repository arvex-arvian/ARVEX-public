"""Fixed-price bid templates for Freelancer.com gigs (#1082).

Plain data and no I/O, like `offer.py`: one template per service in `SERVICES`, in the same order. A template
is filled in locally with the gig's safe title, a fixed price and the turnaround, with no call to Claude.
ARVEX only puts the bid on the clipboard; Dilshan reads it and presses Submit himself.

The gig title comes from a stranger's email, so `safe_title()` makes it one short line with no links or
email addresses before it goes in.
"""

from __future__ import annotations

import re
from dataclasses import dataclass

from .offer import SERVICES, Service

MAX_TITLE = 80  # characters of the gig title put in a bid
SHORT_WORDS = 8  # words of the title ARVEX says aloud
DAILY_CAP = 5  # bid drafts a Melbourne day

_URL = re.compile(r"(?:https?://|www\.)\S+", re.I)
_EMAIL = re.compile(r"\S+@\S+\.\S+")


@dataclass(frozen=True)
class BidTemplate:
    service: str  # the matching `Service.name`
    text: str  # placeholders: {title}, {price} (whole US$) and {days}


@dataclass(frozen=True)
class Bid:
    service: str
    title: str  # the safe title
    price: int  # US$, fixed price
    days: int
    text: str


TEMPLATES: tuple[BidTemplate, ...] = (
    BidTemplate(
        "CI/CD pipelines",
        'Hi, thanks for posting "{title}". I can build or fix your pipeline in GitHub Actions or Azure DevOps '
        "so it builds, tests and deploys on every push. I'd start by reading your current setup, then send you "
        "a short plan before changing anything. Fixed price: US${price}, delivered in {days} days. I use AI "
        "tools to work faster and check every change myself. Happy to answer questions first.",
    ),
    BidTemplate(
        "Docker and cloud deploys",
        'Hi, thanks for posting "{title}". I can put your app in Docker and deploy it to Google Cloud Run, '
        "App Engine, Azure Web Apps or AKS, with clear notes so you can redeploy it yourself. Fixed price: "
        "US${price}, delivered in {days} days. I use AI tools to work faster and check every step myself. "
        "Happy to answer questions first.",
    ),
    BidTemplate(
        "MLOps and monitoring",
        'Hi, thanks for posting "{title}". I can deploy your model as a service, with logging and a Grafana '
        "dashboard so you can see how it's doing. Fixed price: US${price}, delivered in {days} days. I use AI "
        "tools to work faster and check the result myself. Happy to answer questions first.",
    ),
    BidTemplate(
        "AI coding-agent setup",
        'Hi, thanks for posting "{title}". I can set up safe rules for AI coding agents in your project: a rules '
        "file the agents follow, automatic checks on every change they make, and tokens with only the access "
        "they need. Fixed price: US${price}, delivered in {days} days. I use AI tools to work faster and check "
        "each step myself. Happy to answer questions first.",
    ),
    BidTemplate(
        "AI chatbots",
        'Hi, thanks for posting "{title}". I can build a simple chatbot that answers questions about your '
        "business, built on an AI model and kept to the answers you approve. Fixed price: US${price}, "
        "delivered in {days} days. Happy to answer questions first.",
    ),
    BidTemplate(
        "Python scripts",
        'Hi, thanks for posting "{title}". I can write a small Python or Django job that does exactly this '
        "one thing, with a short note on how to run it. Fixed price: US${price}, delivered in {days} days. "
        "I use AI tools to work faster and test the script myself. Happy to answer questions first.",
    ),
    BidTemplate(
        "Excel automation",
        'Hi, thanks for posting "{title}". I can set up the sheets, formulas or macros so this repeated work '
        "happens for you. Fixed price: US${price}, delivered in {days} days. I use AI tools to work faster "
        "and test the workbook myself. Happy to answer questions first.",
    ),
)


def service_named(name: str | None) -> Service | None:
    return next((s for s in SERVICES if s.name == name), None)


def template_for(service: str | None) -> BidTemplate | None:
    return next((t for t in TEMPLATES if t.service == service), None)


def safe_title(title: str) -> str:
    """The gig title as one line, with links and email addresses removed, at most 80 characters."""
    text = _URL.sub(" ", str(title or ""))
    text = _EMAIL.sub(" ", text)
    text = " ".join(text.split())
    if len(text) > MAX_TITLE:
        text = text[:MAX_TITLE - 3].rstrip() + "..."
    return text or "your project"


def short_title(title: str) -> str:
    """The safe title cut to about eight words, for saying aloud."""
    words = safe_title(title).split()
    return " ".join(words[:SHORT_WORDS])


def bid_price(service: Service, budget: dict | None) -> int:
    """The gig's fixed budget if it is at least our starting price, otherwise our starting price."""
    if budget and budget.get("kind") == "fixed":
        try:
            amount = float(budget.get("high", 0))
        except (TypeError, ValueError):
            amount = 0.0
        if amount >= service.price_usd:
            return int(round(amount))
    return service.price_usd


def fill(service: Service, title: str, budget: dict | None) -> Bid | None:
    """The filled-in bid for a gig, or None when the service has no template."""
    template = template_for(service.name)
    if template is None:
        return None
    safe = safe_title(title)
    price = bid_price(service, budget)
    text = template.text.format(title=safe, price=price, days=service.days)
    return Bid(service.name, safe, price, service.days, text)
