"""The shop check: today's counts per site, the spoken tally and `data/shop/shop-check.json`, moved out of
`inbox.py` (#1744). Counts and mail ids only: never amounts, names, addresses, subjects or bodies.
"""

from __future__ import annotations

import datetime as dt
import json
import os
from dataclasses import dataclass, field
from typing import Any

from .inbox_sites import CHECK_AT, FILE, MESSAGE, NAMES, NO_MAIL, RAN, SALE, SEEN_KEEP, SITES
from .store import ShopStore


def _plural(n: int, one: str, many: str) -> str:
    return f"{n} {one if n == 1 else many}"


def _joined(parts: list[str], last: str) -> str:
    return parts[0] if len(parts) == 1 else f"{', '.join(parts[:-1])} {last} {parts[-1]}"


@dataclass
class Tally:
    """One day's counts per site. `left_out` holds sites whose sales have no source (Gumroad before its first
    sync); their messages still count."""

    day: str
    counts: dict[str, dict[str, int]] = field(default_factory=lambda: {s: {SALE: 0, MESSAGE: 0} for s in SITES})
    left_out: list[str] = field(default_factory=list)
    seen: list[str] = field(default_factory=list)  # mail ids already counted, kept across days
    status: str = RAN

    def add(self, site: str, kind: str) -> None:
        self.counts[site][kind] += 1

    def parts(self) -> tuple[list[str], list[str]]:
        """(["1 Leanpub sale", "2 People Per Hour messages"], ["Apify", "Gumroad"]): sales before messages."""
        found, empty = [], []
        for site, name in NAMES.items():
            sales = 0 if site in self.left_out else self.counts[site][SALE]
            messages = self.counts[site][MESSAGE]
            if sales:
                found.append(_plural(sales, f"{name} sale", f"{name} sales"))
            if messages:
                found.append(_plural(messages, f"{name} message", f"{name} messages"))
            if not sales and not messages and site not in self.left_out:
                empty.append(name)
        return found, empty

    def said(self) -> str:
        """The spoken tally: counts only."""
        found, empty = self.parts()
        if not found:
            line = f"Nothing new today on {_joined(empty, 'or')}." if empty else "Nothing new today."
        else:
            line = f"Today: {_joined(found, 'and')}."
            if empty:
                line += f" Nothing on {_joined(empty, 'or')}."
        if "gumroad" in self.left_out:
            line += " Gumroad sales aren't connected, so I left them out."
        return line

    def result(self, drafts: int) -> str:
        """The autopilot's result line: "1 Leanpub sale, 2 People Per Hour messages, 2 reply drafts"."""
        found, _ = self.parts()
        if drafts:
            found.append(_plural(drafts, "reply draft", "reply drafts"))
        return ", ".join(found) if found else "nothing new on the shop sites"


NOT_RUN = (f"The shop check hasn't run yet today. It runs at {CHECK_AT.hour % 12 or 12}:{CHECK_AT.minute:02d} "
           f"{'AM' if CHECK_AT.hour < 12 else 'PM'}, or say run the shop check now.")
CANT_CHECK = "I can't check the shops yet, the mailbox isn't connected."
UNREADABLE = "I couldn't read the shop check just now."


class TallyLog:
    """`data/shop/shop-check.json`: today's counts and the ids already counted, nothing else."""

    def __init__(self, store: ShopStore) -> None:
        self.store = store
        self.path = store.root / FILE

    def read(self) -> Tally | None:
        """The saved tally, or None if there is none or it can't be read."""
        try:
            raw: Any = json.loads(self.path.read_text(encoding="utf-8"))
            tally = Tally(day=str(raw["day"]), status=str(raw.get("status", RAN)),
                          left_out=[str(s) for s in raw.get("left_out", []) if s in SITES],
                          seen=[str(i) for i in raw.get("seen", [])])
            for site, kinds in raw.get("counts", {}).items():
                if site in SITES:
                    for kind in (SALE, MESSAGE):
                        tally.counts[site][kind] = max(int(kinds.get(kind, 0)), 0)
        except (OSError, ValueError, TypeError, KeyError, AttributeError):
            return None
        return tally

    def today(self, day: dt.date) -> Tally:
        """Today's tally to add to: a new day starts at zero but keeps the ids already counted."""
        old = self.read()
        if old is not None and old.day == day.isoformat():
            old.status = RAN
            return old
        return Tally(day=day.isoformat(), seen=old.seen if old is not None else [])

    def save(self, tally: Tally) -> None:
        with self.store.lock:
            self.path.parent.mkdir(parents=True, exist_ok=True)
            tmp = self.path.with_suffix(".tmp")
            data = {"day": tally.day, "status": tally.status, "counts": tally.counts, "left_out": tally.left_out,
                    "seen": tally.seen[-SEEN_KEEP:]}
            tmp.write_text(json.dumps(data), encoding="utf-8")
            os.replace(tmp, self.path)

    def no_mail(self, day: dt.date) -> None:
        """The check ran without a mailbox: the voice answer says so instead of last counts."""
        tally = self.today(day)
        tally.status = NO_MAIL
        self.save(tally)


def spoken(tally: Tally | None, day: dt.date) -> str:
    """The answer to "how are the new shops doing?", from the tally file only."""
    if tally is None or tally.day != day.isoformat():
        return NOT_RUN
    if tally.status == NO_MAIL:
        return CANT_CHECK
    return tally.said()
