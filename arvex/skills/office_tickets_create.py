""""Create a ticket: X" for the office tickets skill (#1247): ask with a spoken yes, then create it on Gitea.

Moved out of `office_tickets.py` (#1750), which re-exports every name. No yes, no ticket, and a title is never
logged. Claude files one from any wording with `create_office_ticket` (#1963): the same cleaning, question and lines,
and its note is read back whole, so nothing reaches the office that the owner didn't hear (#2302).
"""

from __future__ import annotations

import asyncio
import logging

from ..memory_words import looks_secret
from ..text import clean_for_speech
from ..tools import Tier, Tool, ToolContext, ToolResult
from ..watch.gitea import GiteaError
from . import SkillContext
from ._office_status_text import clean_title

log = logging.getLogger("arvex.skills.office_tickets")  # the same logger as before the split (#1750)

TICKET_BODY = "Filed by voice."
POST_TIMEOUT = 8.0  # inside the tool's own 10 s, so a slow server gets our NOT_TOLD line, not a generic timeout
MAX_TITLE = 120
MAX_NOTE = 400
NOTE_WORDS = 50  # the note is read back whole, so it is cut here, before the question, never inside it

BAD_TOKEN = "The office's server turned my token down. The Gitea token in my settings needs checking."
ASK_TITLE = "What should the ticket say? Say create a ticket, then the title."
BAD_TITLE = "I can't use that title: it looks like a secret, or there's nothing to read back. No ticket created."
NOT_CREATED = "No ticket created."
NO_WAY_TO_ASK = "I can't ask you to confirm right now, so no ticket was created."
NOT_TOLD = "The office's server didn't answer, so I can't say if the ticket was created. Check before you ask again."
TURNED_DOWN = "The office's server turned the ticket down, so no ticket was created."
NO_NUMBER = "The ticket went in, but the server didn't give me its number."


class _CreateTicket(Tool):
    """`create_office_ticket`: Claude files a ticket from any wording (#1963). `_CREATE_TOOL` (no owner) is only the
    phrase path's handle for the spoken question and is never run. The read-back is the cleaned title and the whole
    note, cut to NOTE_WORDS first, so what is heard is what is sent (#2302)."""

    name = "create_office_ticket"
    description = (
        "Files a ticket for the office on Gitea. Use it whenever the owner asks, in any words, to make, file, open, "
        "raise or log a ticket, bug or issue. Give title as a short plain phrase of up to twelve words, in the "
        "owner's words, without \"ticket\", \"please\" or your name. Add body only when the owner gave details "
        "that don't fit the title, at most two sentences. The system reads both back and asks before filing, so don't "
        "announce it or ask yourself. After it returns, say the result line as it is. Never put passwords, keys "
        "or tokens in either field."
    )
    input_schema = {"type": "object", "required": ["title"], "properties": {
        "title": {"type": "string", "maxLength": MAX_TITLE},
        "body": {"type": "string", "maxLength": MAX_NOTE},
    }}
    tier = Tier.CONFIRM
    max_describe_words = 70  # "Create a ticket called" + a 12-word title + ", with the note:" + NOTE_WORDS, never cut
    untrusted = False  # the result is one of our own fixed lines

    def __init__(self, owner: TicketCreate | None = None) -> None:
        self.owner = owner

    def precheck(self, args: dict) -> str | None:
        return None if _sendable(args) else BAD_TITLE

    def describe(self, args: dict) -> str | None:
        if self.owner is None:  # the phrase path cleaned it once already; cleaning is not idempotent ("Bug: Bug:")
            return f"Create a ticket called {args.get('title')}"
        return _read_back(*_fields(args))

    async def run(self, args: dict, ctx: ToolContext) -> ToolResult:
        if self.owner is None or not _sendable(args):
            return ToolResult(BAD_TITLE, ok=False)
        title, note = _fields(args)
        if ctx.cancelled.is_set():  # the brain gave up while the question was open
            return ToolResult(NOT_CREATED, ok=False)
        line, _, ok = await self.owner._post_ticket(title, note)
        return ToolResult(line, ok=ok)


def _fields(args: dict) -> tuple[str, str]:
    """The cleaned title ("" for a secret or nothing left) and the note as it is spoken: `clean_for_speech` drops
    code blocks and link targets, so it runs before the NOTE_WORDS cut and the POST sends only that (#2302)."""
    title, note = args.get("title"), args.get("body")
    title = clean_title(title[:MAX_TITLE]) if isinstance(title, str) else ""
    return title, (" ".join(clean_for_speech(note[:MAX_NOTE]).split()[:NOTE_WORDS]) if isinstance(note, str) else "")


def _read_back(title: str, note: str) -> str:
    return f"Create a ticket called {title}" + (f", with the note: {note}" if note else "")


def _sendable(args: dict) -> bool:
    """A title is left, neither the note nor the raw body looks secret, and the read-back speaks exactly what is sent:
    when a second cleaning still changes it (nested markup), the owner would hear something else."""
    title, note = _fields(args)
    body = args.get("body")
    if not title or looks_secret(note) or (isinstance(body, str) and looks_secret(body)):
        return False
    phrase = _read_back(title, note)
    return clean_for_speech(phrase) == phrase


_CREATE_TOOL = _CreateTicket()


class TicketCreate:
    """The create half of `OfficeTicketsSkill`, which sets `self.client`."""

    async def _create(self, ctx: SkillContext, title: str, said: bool) -> str:
        if not title:
            return BAD_TITLE if said else ASK_TITLE
        assistant = ctx.assistant
        if assistant is None or not hasattr(assistant, "confirm_tool"):
            return NO_WAY_TO_ASK  # nobody to ask, so nothing is created
        confirmer = getattr(assistant, "confirmer", None)
        before = getattr(confirmer, "last_line", None)
        if not await assistant.confirm_tool(_CREATE_TOOL, {"title": title}, Tier.CONFIRM):
            await self._log_action(ctx, False, "not confirmed")
            return NOT_CREATED if getattr(confirmer, "last_line", None) == before else ""
        line, result, ok = await self._post_ticket(title)
        await self._log_action(ctx, True, result, ok=ok)
        return line

    async def _post_ticket(self, title: str, note: str = "") -> tuple[str, str, bool]:
        """Create the ticket after the yes: (the line to say, the action-log result, ok). Shared by the phrase and
        Claude's tool, so both say the same lines. Never tried twice (it may have gone in) and never logs the title."""
        body = f"{TICKET_BODY}\n\n{note}" if note else TICKET_BODY
        try:
            made = await asyncio.wait_for(self.client.call("POST", "/issues", body={"title": title, "body": body}),
                                          POST_TIMEOUT)
        except (GiteaError, asyncio.TimeoutError) as exc:
            status = getattr(exc, "status", None)
            if status in (401, 403):
                return BAD_TOKEN, "failed", False
            return (NOT_TOLD if status is None else TURNED_DOWN), "failed", False
        number = made.get("number") if isinstance(made, dict) else None
        if not isinstance(number, int):
            return NO_NUMBER, "ticket created, no number", True
        log.info("Office: ticket %d created by voice.", number)
        return f"Ticket {number} created.", f"ticket {number} created", True

    async def _log_action(self, ctx: SkillContext, confirmed: bool, result: str, ok: bool = True) -> None:
        """One action-log line: what happened, never the title. A failed save never changes the reply."""
        actions = getattr(ctx.assistant, "actions", None)
        if actions is None:
            return
        try:
            await actions.record(source="voice", tool=_CREATE_TOOL.name, args={}, tier=Tier.CONFIRM.value,
                                 decision="allowed" if confirmed else "declined", confirmed=confirmed, how="voice",
                                 ok=ok and confirmed, result=result, trusted=True)
        except Exception as exc:  # noqa: BLE001 - the ticket exists or not whatever the log says
            log.warning("Couldn't log the ticket action (%s)", type(exc).__name__)
