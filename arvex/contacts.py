"""One local address book (data/contacts.toml) so "text Mum", "call Sam" and "email Priya" mean one person.

This module only finds the right person and builds the read-back. Sending is done by other features
(#87, #120, #121) through `send_to_contact`, which goes through the tool policy as a CONFIRM tier.
Phone numbers and addresses are never logged, never put in a spoken sentence and never given to Claude.
"""

from __future__ import annotations

import logging
from collections.abc import Awaitable, Callable
from dataclasses import dataclass, field
from pathlib import Path

try:
    import tomllib
except ModuleNotFoundError:  # Python 3.10
    import tomli as tomllib

from .config import PROJECT_ROOT
from .tools import Tier, Tool, ToolContext, ToolResult
from .tools.policy import Confirmer, ToolPolicy, deny_all

log = logging.getLogger(__name__)

CONTACTS_FILE = PROJECT_ROOT / "data" / "contacts.toml"  # data/ is git-ignored
MAX_CONTACTS = 500
MAX_FIELD = 200
TEXT, CALL, EMAIL = "text", "call", "email"
CHANNELS = (TEXT, CALL, EMAIL)
_MISSING = {TEXT: "a number", CALL: "a number", EMAIL: "an email address"}


def norm(name: str) -> str:
    """Case and extra spaces do not matter: "mum", "Mum " and "MUM" are one key."""
    return " ".join(name.split()).casefold()


@dataclass(frozen=True)
class Contact:
    name: str
    phone: str = field(default="", repr=False)
    email: str = field(default="", repr=False)
    aliases: tuple[str, ...] = ()

    def keys(self) -> set[str]:
        return {norm(self.name), *(norm(a) for a in self.aliases)} - {""}

    def reach(self, channel: str) -> str:
        """The number or address for a channel ("" when there is none). Only senders may use it."""
        return self.email if channel == EMAIL else self.phone


@dataclass(frozen=True)
class Lookup:
    contact: Contact | None
    said: str = ""  # a spoken question or explanation when contact is None


def _text(value: object) -> str | None:
    """A trimmed string, "" when absent, None when it is the wrong type or too long."""
    if value is None:
        return ""
    if not isinstance(value, str) or len(value) > MAX_FIELD:
        return None
    return value.strip()


def _parse(entry: object) -> Contact | None:
    if not isinstance(entry, dict):
        return None
    name, phone, email = _text(entry.get("name")), _text(entry.get("phone")), _text(entry.get("email"))
    raw = entry.get("aliases", [])
    if not name or phone is None or email is None or not isinstance(raw, list):
        return None
    aliases = [_text(a) for a in raw]
    if any(not a for a in aliases):
        return None
    return Contact(name, phone, email, tuple(a for a in aliases if a))


class ContactBook:
    def __init__(self, path: Path | None = None) -> None:
        self.path = path or CONTACTS_FILE
        self.contacts: list[Contact] = []

    def load(self) -> int:
        """Read the file again. A missing or unreadable file gives an empty list, a bad entry is skipped."""
        try:
            with open(self.path, "rb") as f:
                data = tomllib.load(f)
        except FileNotFoundError:
            data = {}
        except (OSError, tomllib.TOMLDecodeError, UnicodeDecodeError) as exc:
            log.warning("Could not read %s (%s); the contacts list is empty.", self.path.name, type(exc).__name__)
            data = {}
        entries = data.get("contacts", [])
        if not isinstance(entries, list):
            log.warning("%s: contacts must be a list of [[contacts]] tables.", self.path.name)
            entries = []
        if len(entries) > MAX_CONTACTS:
            log.warning("%s: only the first %d contacts are used.", self.path.name, MAX_CONTACTS)
        contacts: list[Contact] = []
        for number, entry in enumerate(entries[:MAX_CONTACTS], 1):
            contact = _parse(entry)
            if contact is None:  # the entry itself is never logged, it holds personal data
                log.warning("%s: contact entry %d skipped (needs a text name; phone, email and aliases "
                            "are optional).", self.path.name, number)
            else:
                contacts.append(contact)
        self.contacts = contacts
        return len(contacts)

    def names(self) -> list[str]:
        return [c.name for c in self.contacts]

    def by_email(self, address: str) -> Contact | None:
        """The contact who owns this address (case does not matter), or None."""
        key = address.strip().casefold()
        return next((c for c in self.contacts if key and c.email.casefold() == key), None)

    def find(self, who: str, channel: str = TEXT) -> Lookup:
        """The one contact for `who`, or a spoken question. Never guesses between two people."""
        key = norm(who)
        shown = " ".join(who.split())
        matches = [c for c in self.contacts if key and key in c.keys()]
        if not matches:
            return Lookup(None, f"I don't have a {shown} in your contacts." if shown else "Who do you mean?")
        if len(matches) > 1:
            first, last = ", ".join(c.name for c in matches[:-1]), matches[-1].name
            return Lookup(None, f"Which {shown} do you mean, {first} or {last}?")
        contact = matches[0]
        if not contact.reach(channel):
            return Lookup(None, f"I don't have {_MISSING[channel]} for {contact.name}.")
        return Lookup(contact)


def read_back(contact: Contact, channel: str, message: str = "") -> str:
    """One spoken sentence ending in a question. It names the person, never the number or address."""
    if channel == CALL:
        return f"Call {contact.name}. Shall I ring them?"
    verb = "Email" if channel == EMAIL else "Text"
    text = " ".join(message.split())
    return f"{verb} {contact.name}: {text}. Shall I send it?" if text else f"{verb} {contact.name}. Shall I send it?"


# Does the real send: (contact, channel, message) -> whether it went. Provided by #87, #120 and #121.
Sender = Callable[[Contact, str, str], Awaitable[bool]]


class SendToContactTool(Tool):
    """Wraps a sender so it only runs through the policy as a CONFIRM tool. Its args hold the name, not the number."""

    name = "send_to_contact"
    description = "Text, call or email a person from the owner's contacts."
    tier = Tier.CONFIRM
    untrusted = False

    def __init__(self, sender: Sender, book: ContactBook) -> None:
        self._sender, self._book = sender, book

    async def run(self, args: dict, ctx: ToolContext) -> ToolResult:
        channel = str(args.get("channel", ""))
        found = self._book.find(str(args.get("to", "")), channel)
        if found.contact is None:
            return ToolResult(found.said, ok=False)
        if ctx.cancelled.is_set():
            return ToolResult("Cancelled.", ok=False)
        ok = await self._sender(found.contact, channel, str(args.get("message", "")))
        return ToolResult("Sent." if ok else "I couldn't send that.", ok=ok)


async def send_to_contact(book: ContactBook, policy: ToolPolicy, sender: Sender, who: str, channel: str,
                          message: str = "", confirm: Confirmer = deny_all) -> str:
    """Find the person, then send only after a yes through the policy. Returns what ARVEX says."""
    if channel not in CHANNELS:
        return "I can only text, call or email."
    found = book.find(who, channel)
    if found.contact is None:
        return found.said
    tool = SendToContactTool(sender, book)
    args = {"to": found.contact.name, "channel": channel, "message": message}
    verdict = await policy.check(tool, args, confirm)
    if not verdict.allowed:
        return "Okay, I won't send it."
    result = await tool.run(args, ToolContext())
    await policy.finish(tool, args, verdict, result.ok, result.text)
    return result.text
