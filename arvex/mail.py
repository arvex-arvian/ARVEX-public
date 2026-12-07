"""The mail half of the MailCalendar adapter (design: docs/design/email-calendar.md).

Tools talk only to this Protocol. A real provider (Gmail or Outlook), sign-in and the keyring token
store come in later tickets; until then ``FakeMail`` serves tests.
"""

from __future__ import annotations

import datetime as dt
from dataclasses import dataclass, field
from typing import Protocol


class MailError(Exception):
    """The provider could not be reached or failed."""


class MailNotSignedIn(MailError):
    """No usable sign-in. Tools never start a sign-in themselves."""


class MailScopeMissing(MailNotSignedIn):
    """Signed in, but without permission to send (the read-only scope)."""


@dataclass
class MailItem:
    id: str
    sender: str  # display name, as the provider gives it
    subject: str
    snippet: str
    received: dt.datetime
    body: str = ""  # may be HTML
    sender_address: str = field(default="", repr=False)  # where a reply goes; never spoken or logged


class MailCalendar(Protocol):
    can_send: bool  # False on the read-only adapter: the send tools are not registered then

    async def unread(self, limit: int, sender: str | None = None,
                     since: dt.date | None = None) -> tuple[int, list[MailItem]]:
        """The total unread count that matches, and up to ``limit`` newest items."""
        ...

    async def read(self, id: str) -> MailItem | None:
        """One message with its body, or None if there is no such message."""
        ...

    async def send(self, to: str, subject: str, body: str, reply_to_id: str | None = None) -> str:
        """Send one email. Returns the provider's message id. Called at most once per confirmed yes."""
        ...

    async def save_draft(self, to: str, subject: str, body: str, reply_to_id: str | None = None) -> str:
        """Save one email as a draft without sending it. Returns the provider's draft id."""
        ...


class FakeMail:
    """In-memory mail for tests. Set ``error`` to make every call fail.

    ``sent`` and ``drafts`` record (to, subject, body, reply_to_id). Sending is off unless ``can_send``.
    """

    def __init__(self, items: list[MailItem] | None = None, error: Exception | None = None,
                 can_send: bool = False) -> None:
        self.items = list(items or [])
        self.error = error
        self.can_send = can_send
        self.calls: list[str] = []
        self.sent: list[tuple[str, str, str, str | None]] = []
        self.drafts: list[tuple[str, str, str, str | None]] = []

    async def unread(self, limit, sender=None, since=None):
        self.calls.append("unread")
        if self.error:
            raise self.error
        hits = [m for m in self.items
                if (not sender or sender.casefold() in m.sender.casefold())
                and (since is None or m.received.date() >= since)]
        hits.sort(key=lambda m: m.received, reverse=True)
        return len(hits), hits[:limit]

    async def read(self, id):
        self.calls.append("read")
        if self.error:
            raise self.error
        return next((m for m in self.items if m.id == id), None)

    async def send(self, to, subject, body, reply_to_id=None):
        self.calls.append("send")
        if self.error:
            raise self.error
        self.sent.append((to, subject, body, reply_to_id))
        return f"sent{len(self.sent)}"

    async def save_draft(self, to, subject, body, reply_to_id=None):
        self.calls.append("save_draft")
        if self.error:
            raise self.error
        self.drafts.append((to, subject, body, reply_to_id))
        return f"draft{len(self.drafts)}"
