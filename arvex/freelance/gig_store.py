"""The scored gigs kept in `data/freelance/gigs.json` (git-ignored) and the mail checks that fill it (#857).

The same email is never scored twice. PeoplePerHour buyer messages (#1076) are only counted. Mail is only read:
nothing is sent, replied to, marked read or deleted. Split out of `gigs.py` (#1738).
"""

from __future__ import annotations

import datetime as dt
import json
import logging
import os
from collections.abc import Callable
from dataclasses import asdict
from pathlib import Path

from ..config import PROJECT_ROOT
from .gig_mail import Gig, gig_from_mail, is_gig_alert, is_pph_message
from .gig_score import HOURLY_RATE, WORTH_A_LOOK, Score, score

log = logging.getLogger(__name__)

DEFAULT_PATH = PROJECT_ROOT / "data" / "freelance" / "gigs.json"
KEEP = 300  # newest gigs kept in the store


class GigStore:
    """Scored gigs and the emails already looked at, in one JSON file. A broken file starts empty."""

    def __init__(self, path: Path | None = DEFAULT_PATH) -> None:
        self.path = path
        self.items: list[dict] = []  # {"gig": {...}, "score": {...}}, newest first
        self.mail_ids: list[str] = []
        self.bid_day = ""  # the Melbourne day the bid count is for (#1082)
        self.bid_gigs: list[str] = []  # ids of the gigs a bid was drafted for that day
        self.drafted: list[str] = []  # ids of every gig a bid was drafted for, so none is drafted twice
        self._load()

    def _load(self) -> None:
        if self.path is None or not self.path.is_file():
            return
        try:
            data = json.loads(self.path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            log.warning("The gig list in %s can't be read; starting a new one.", self.path.name)
            return
        if isinstance(data, dict):
            self.items = [i for i in data.get("gigs", []) if isinstance(i, dict) and "gig" in i and "score" in i]
            self.mail_ids = [str(m) for m in data.get("mail_ids", [])][-KEEP * 2:]
            bids = data.get("bids")
            if isinstance(bids, dict) and isinstance(bids.get("gigs"), list):
                self.bid_day = str(bids.get("day", ""))
                self.bid_gigs = [str(g) for g in bids["gigs"]]
            if isinstance(bids, dict) and isinstance(bids.get("drafted"), list):
                self.drafted = [str(g) for g in bids["drafted"]][-KEEP:]

    def save(self) -> None:
        if self.path is None:
            return
        self.path.parent.mkdir(parents=True, exist_ok=True)
        tmp = self.path.with_name(self.path.name + ".tmp")
        tmp.write_text(json.dumps({"gigs": self.items[:KEEP], "mail_ids": self.mail_ids[-KEEP * 2:],
                                   "bids": {"day": self.bid_day, "gigs": self.bid_gigs,
                                            "drafted": self.drafted[-KEEP:]}}), encoding="utf-8")
        os.replace(tmp, self.path)

    def has(self, gig_id: str) -> bool:
        return any(i["gig"].get("id") == gig_id for i in self.items)

    def seen_mail(self, mail_id: str) -> bool:
        return mail_id in self.mail_ids

    def note_mail(self, mail_id: str) -> None:
        """Remember an email that isn't a gig (a PeoplePerHour message), so it is announced once."""
        if mail_id not in self.mail_ids:
            self.mail_ids.append(mail_id)

    def add(self, gig: Gig, result: Score) -> bool:
        """Keep a scored gig, newest first. False when the same gig is already kept."""
        if gig.mail_id and gig.mail_id not in self.mail_ids:
            self.mail_ids.append(gig.mail_id)
        if self.has(gig.id):
            return False
        self.items.insert(0, {"gig": asdict(gig), "score": asdict(result)})
        del self.items[KEEP:]
        return True

    def recent(self, since: str = "") -> list[tuple[dict, dict]]:
        """Every gig found at or after `since` (an ISO time), best score first."""
        found = [(i["gig"], i["score"]) for i in self.items if str(i["gig"].get("found", "")) >= since]
        return sorted(found, key=lambda pair: -int(pair[1].get("points", 0)))

    def bids_on(self, day: str) -> list[str]:
        """The gigs a bid was drafted for on `day` (a Melbourne date); an older day counts as none."""
        return list(self.bid_gigs) if self.bid_day == day else []

    def add_bid(self, day: str, gig_id: str) -> None:
        """Count a bid drafted for `gig_id` on `day`. Only that day is kept, so the count resets at midnight."""
        if self.bid_day != day:
            self.bid_day, self.bid_gigs = day, []
        if gig_id not in self.bid_gigs:
            self.bid_gigs.append(gig_id)
        if gig_id not in self.drafted:
            self.drafted.append(gig_id)
            del self.drafted[:-KEEP]

    def best(self, n: int = 3, since: str = "") -> list[tuple[dict, dict]]:
        """The top `n` gigs worth a look (found at or after `since`, an ISO time), best first."""
        good = [(i["gig"], i["score"]) for i in self.items
                if i["score"].get("refused") is None and i["score"].get("points", 0) >= WORTH_A_LOOK
                and str(i["gig"].get("found", "")) >= since]
        return sorted(good, key=lambda pair: -int(pair[1].get("points", 0)))[:n]


async def check_mail(mail, store: GigStore, now: Callable[[], dt.datetime] = dt.datetime.now,
                     rate: float = HOURLY_RATE, limit: int = 50) -> list[tuple[Gig, Score]]:
    """Score the new gig alert emails. Reads only: nothing is sent, replied to or marked."""
    _, items = await mail.unread(limit)
    found: list[tuple[Gig, Score]] = []
    changed = False
    for item in items:
        if store.seen_mail(item.id) or not is_gig_alert(item):
            continue
        if not item.body:
            full = await mail.read(item.id)
            item = full or item
        gig = gig_from_mail(item, now())
        result = score(gig, rate)
        changed = True
        if store.add(gig, result):
            found.append((gig, result))
    if changed:
        store.save()
    return found


async def new_messages(mail, store: GigStore, limit: int = 50) -> list[str]:
    """The ids of PeoplePerHour message emails not announced yet. Nothing is kept here: `remember_messages`
    keeps them once they have been said, so a lost alert is tried again next check. Reads only: nothing is
    sent, replied to, marked read or deleted."""
    _, items = await mail.unread(limit)
    return [item.id for item in items if is_pph_message(item) and not store.seen_mail(item.id)]


def remember_messages(store: GigStore, mail_ids: list[str]) -> None:
    """Keep announced message ids in the store, so each one is said once."""
    for mail_id in mail_ids:
        store.note_mail(mail_id)
    if mail_ids:
        try:
            store.save()
        except OSError as exc:  # this run still remembers them
            log.warning("The gig list couldn't be saved (%s)", type(exc).__name__)


async def count_messages(mail, limit: int = 50) -> int:
    """How many unread PeoplePerHour message emails there are, announced or not. Reads only."""
    _, items = await mail.unread(limit)
    return sum(1 for item in items if is_pph_message(item))
