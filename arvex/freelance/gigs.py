"""Find and score freelance gigs (#857): from gig alert emails, or text Dilshan pastes or copies.

ARVEX finds and scores; it never applies, bids or messages anyone. A gig is matched to a service from
`offer.SERVICES` (earlier services score higher: DevOps and cloud work first), checked against the
never-take list, and its budget is compared with the service's starting price or Dilshan's hourly rate.
Scores are 0 to 100, worked out locally with no call to Claude, so they are quick and free.

Gig text is data from strangers: it is only matched against keyword lists here, never followed. The
scored gigs are kept in `data/freelance/gigs.json` (git-ignored) so the same email is never scored twice,
and the proposal writer (#858) picks them up from there.

PeoplePerHour buyer messages (#1076) are only counted: ARVEX says how many came in, never who sent them,
what they say or a link, and it never replies, marks them read or deletes them.

The code lives in `gig_mail` (alerts, budgets, `Gig`), `gig_score` (`score`) and `gig_store` (`GigStore`, the
mail checks) since #1738; every public name is re-exported here, so `from arvex.freelance.gigs import ...` works.
"""

from __future__ import annotations

from .gig_mail import (
    HOURLY_MARK,
    MAX_TEXT,
    PPH_DOMAIN,
    SITES,
    Budget,
    Gig,
    gig_from_mail,
    gig_from_paste,
    gig_id,
    is_gig_alert,
    is_pph_message,
    parse_budget,
    plain,
    site_of,
)
from .gig_score import HOURLY_RATE, WORTH_A_LOOK, Score, score
from .gig_store import DEFAULT_PATH, KEEP, GigStore, check_mail, count_messages, new_messages, remember_messages

__all__ = [
    "DEFAULT_PATH", "HOURLY_MARK", "HOURLY_RATE", "KEEP", "MAX_TEXT", "PPH_DOMAIN", "SITES", "WORTH_A_LOOK",
    "Budget", "Gig", "GigStore", "Score", "check_mail", "count_messages", "gig_from_mail", "gig_from_paste",
    "gig_id", "is_gig_alert", "is_pph_message", "new_messages", "parse_budget", "plain", "remember_messages",
    "score", "site_of", "spoken_gig",
]


def spoken_gig(gig: dict, result: dict) -> str:
    """One line for a gig: title, site, service (or "contest") and score. Never the client's name or the link."""
    title = " ".join(str(gig.get("title", "a gig")).split())[:70]
    site = f" on {gig['site']}" if gig.get("site") else ""
    what = "contest" if gig.get("kind") == "contest" else result.get("service") or "no service of ours"
    return f"{title}{site}, {what}, scores {result.get('points', 0)}"
