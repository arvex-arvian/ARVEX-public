"""The mail ARVEX showed this session, and the Draft built from a send call (split from `email.py`, #1764).

Re-exported from `arvex.tools.email`, so `email.<name>` keeps working.
"""

from __future__ import annotations

import re
import time
from collections.abc import Callable
from dataclasses import dataclass, field

from ..contacts import EMAIL, ContactBook
from ..mail import MailItem
from .email_text import (
    _SPACE,
    MAX_SEND_BODY,
    MAX_SUBJECT,
    SAID_BAD_ADDRESS,
    SAID_NO_BODY,
    SAID_NO_REPLY_ADDRESS,
    SAID_TOO_LONG,
    SAID_WHICH_MAIL,
    SESSION_ITEMS,
    SESSION_SECONDS,
    _sender,
    clean,
)


class MailSession:
    """The mail ARVEX listed or read, in memory only: the last 10, forgotten after 15 minutes and on restart.

    "Reply to that" means `last_read`. Claude's tool results are not kept between turns, so the id of the
    mail can't be taken from there, and an id written inside a mail is never accepted: only ids ARVEX showed.
    """

    def __init__(self, clock: Callable[[], float] = time.monotonic) -> None:
        self._clock = clock
        self._items: dict[str, tuple[MailItem, float]] = {}
        self._last_read: tuple[MailItem, float] | None = None

    def _live(self, stamp: float) -> bool:
        return self._clock() - stamp < SESSION_SECONDS

    def remember(self, items: list[MailItem]) -> None:
        now = self._clock()
        for m in items:
            self._items.pop(m.id, None)
            self._items[m.id] = (m, now)
        self._items = {k: v for k, v in self._items.items() if self._live(v[1])}
        while len(self._items) > SESSION_ITEMS:
            del self._items[next(iter(self._items))]  # the oldest first

    def mark_read(self, item: MailItem) -> None:
        self.remember([item])
        self._last_read = (item, self._clock())

    @property
    def last_read(self) -> MailItem | None:
        if self._last_read is None or not self._live(self._last_read[1]):
            return None
        return self._last_read[0]

    def get(self, id: str) -> MailItem | None:
        entry = self._items.get(id)
        return entry[0] if entry and self._live(entry[1]) else None


@dataclass(frozen=True)
class Draft:
    """One email as it will be read back and sent. Built once from the tool's arguments by `resolve`."""

    name: str  # the contact's name, or the sender's display name for a reply to a non-contact
    address: str = field(repr=False)
    subject: str  # exactly what is sent
    body: str = field(repr=False)  # the full text, at most 2000 characters
    reply_to_id: str | None
    known: bool  # the address belongs to a contact
    reply: bool = False
    topic: str = ""  # the original subject of a reply, for speaking ("about ...")


_VALID_ADDRESS = re.compile(r"[^@\s<>,;()\[\]\"']+@[^@\s<>,;()\[\]\"']+\.[^@\s<>,;()\[\]\"']+")
_RE_PREFIX = re.compile(r"(?i)^\s*re\s*:\s*")


def reply_subject(subject: str) -> str:
    """"Re: <subject>", without doubling an existing "Re:"."""
    subject = _SPACE.sub(" ", subject).strip()
    return subject if _RE_PREFIX.match(subject) else f"Re: {subject}".rstrip()


def resolve(args: dict, book: ContactBook, session: MailSession) -> Draft | str:
    """Pure and synchronous. A Draft, or one spoken sentence that says why it can't be made.

    Describe, tier and run all call this, so what is read back, how it is asked and what is sent agree.
    """
    body = str(args.get("body") or "").strip()
    if not body:
        return SAID_NO_BODY
    if len(body) > MAX_SEND_BODY:
        return SAID_TOO_LONG
    given_id = args.get("reply_to_id")
    if args.get("reply") is True or given_id:
        item = session.get(str(given_id)) if given_id else session.last_read
        if item is None:
            return SAID_WHICH_MAIL
        address = item.sender_address.strip()
        if not _VALID_ADDRESS.fullmatch(address):
            return SAID_NO_REPLY_ADDRESS
        contact = book.by_email(address)
        name = contact.name if contact else _sender(item.sender)
        return Draft(name, address, reply_subject(clean(item.subject, MAX_SUBJECT)), body, item.id,
                     contact is not None, True, _RE_PREFIX.sub("", clean(item.subject, MAX_SUBJECT)))
    to = _SPACE.sub(" ", str(args.get("to") or "")).strip()
    if not to:
        return "Who should it go to?"
    subject = _SPACE.sub(" ", str(args.get("subject") or "")).strip()[:MAX_SUBJECT] or "(no subject)"
    if "@" in to:
        if not _VALID_ADDRESS.fullmatch(to):
            return SAID_BAD_ADDRESS
        contact = book.by_email(to)
        return Draft(contact.name if contact else "", to, subject, body, None, contact is not None)
    found = book.find(to, EMAIL)
    if found.contact is None:
        if found.said.startswith("Which"):  # two people match: the book's own question
            return found.said
        return f"I don't have an email for {to[:40]}."
    return Draft(found.contact.name, found.contact.email, subject, body, None, True)
