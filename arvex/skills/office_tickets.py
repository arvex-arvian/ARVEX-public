""""Create a ticket: X", "open PRs" and "pending tickets" on our own Gitea server (#1247).

- create: reads the cleaned title back and asks (the assistant's spoken confirmer, so voice lock also checks the
  yes), then creates the ticket and says its number. No yes, no ticket. It only adds the ticket: no label and no
  queue, so nothing starts until Dilshan says "queue ticket N". Dilshan's own voice only (Confirm tier).
- open PRs: the count, the oldest, then how many are stuck (clash with main, or sent back), have red checks and
  wait for review. A PR counts once, in the first of those that fits. Red means a failed `CI / ...` check only: the
  approval gate, merge conflict check and security scan are not tests, and fail on PRs that are simply waiting.
  A draft or a PR marked ready to merge can be stuck or red, but is never counted as waiting for review.
- pending tickets: the count by stage and by milestone, plus the top few, `priority: high` first.

Needs ARVEX_GITEA_TOKEN like `office_control`; the reads are GET only. The only Gitea text ever spoken is titles
(tickets, PRs, milestones) through `clean_title`, which drops anything that looks like a secret, cut to 8 words.
Bodies and comments are never read, and a title is never logged.

The spoken lines are in `office_tickets_lines.py` and creating a ticket in `office_tickets_create.py` (#1750).
"""

from __future__ import annotations

import asyncio
import logging
import re
from collections.abc import Callable
from datetime import datetime, timezone
from typing import Any

from ..tools import Tier, Tool
from ..watch.gitea import DEFAULT_REPO, DEFAULT_URL, GiteaClient, GiteaError
from . import _FILLERS, Skill, SkillContext, env_str
from .office_control import NOT_SET_UP, UNREACHABLE, _plain
from .office_status import GITEA_PAGE, GITEA_STATUS_PRS, clean_title
from .office_tickets_create import (  # noqa: F401 - moved there (#1750), re-exported
    _CREATE_TOOL,
    ASK_TITLE,
    BAD_TITLE,
    BAD_TOKEN,
    NO_NUMBER,
    NO_WAY_TO_ASK,
    NOT_CREATED,
    NOT_TOLD,
    TICKET_BODY,
    TURNED_DOWN,
    TicketCreate,
    _CreateTicket,
)
from .office_tickets_lines import (  # noqa: F401 - moved there (#1750), re-exported
    CI_CHECK,
    CLASH,
    OPS,
    READY,
    SAY_MILESTONES,
    SENT_BACK,
    STAGES,
    _age,
    _created,
    _milestones_line,
    _oldest_line,
    _short,
    _stage,
    _status_id,
    _stuck,
    _top_line,
    ci_red,
    prs_line,
    tickets_line,
)

log = logging.getLogger(__name__)

MAX_PAGES = 8  # 400 items: the office keeps about 180 tickets open, more than office_status reads

_LEAD = "|".join(re.escape(w) for w in (*_FILLERS, "can you", "could you", "will you", "would you"))
# "make me a ticket for X", "file a bug that X", "open an issue for X" (#1963): a bug or issue, or any verb but create
# and file, needs a connector next, so "open a ticket booking site" and "open issues" stay out.
_CREATE = re.compile(rf"(?:(?:{_LEAD})\b[\s,.!]*)*"
                     r"(?:(?:create|file) (?:me )?(?:a |a new |new )ticket|create ticket"
                     r"|(?:create|file|raise|log|make|open|add) (?:me )?(?:a |an |a new |new )(?:ticket|bug|issue)"
                     r"(?: report)?(?=\s*$|\s*[:,.-]|\s+(?:for|about|called|titled|named|saying|that)\b))"
                     r"\b(?P<rest>.*)", re.IGNORECASE)
_CONNECTOR = re.compile(r"^[\s:,.\-]*(?:(?:for|about|called|titled|named|saying|that says|that)\b[\s:,\-]*)?",
                        re.IGNORECASE)
_TAIL = re.compile(r"[\s.?!]*(?:\bplease\b)?[\s.?!]*$", re.IGNORECASE)
_ASK = r"(?:(?:list|show|read|give|tell|whats|what are)(?: me)?(?: the| my| our)? )?"
_PRS = re.compile(_ASK + r"(?:the |my |our |any )?open (?:prs|pr s|p r s|pull requests)(?: are there)?"
                  r"|how many (?:open )?(?:prs|pr s|p r s|pull requests)(?: are)?(?: open)?(?: are there)?")
_TICKETS = re.compile(_ASK + r"(?:the |my |our |any )?(?:pending|open) tickets(?: are there)?"
                      r"|how many (?:pending|open) tickets(?: are there| do we have)?"
                      r"|(?:how many|what|which) tickets are (?:pending|open)")


class OfficeTicketsSkill(TicketCreate, Skill):
    name = "office_tickets"
    order = 45  # before the web (90) and apps (100) skills, which would take "open PRs" for an app
    run_timeout = 60.0  # the question, the spoken yes and the create call; 30 s is too close

    def __init__(self, client: GiteaClient | None = None,
                 now: Callable[[], datetime] = lambda: datetime.now(timezone.utc)) -> None:
        self.client = client
        self._now = now

    def setup(self, ctx: SkillContext) -> bool:
        if self.client is None:
            token = env_str("ARVEX_GITEA_TOKEN", "").strip()
            if token:
                try:
                    self.client = GiteaClient(env_str("ARVEX_GITEA_URL", DEFAULT_URL).strip() or DEFAULT_URL, token,
                                              env_str("ARVEX_GITEA_REPO", DEFAULT_REPO).strip() or DEFAULT_REPO)
                except ValueError as exc:
                    log.warning("Tickets by voice are off: %s", exc)
        return True  # without a client it still answers, with the "not set up" line

    def tools(self) -> list[Tool]:
        """Claude's `create_office_ticket` (#1963), only with a Gitea client: with none it could only fail."""
        return [_CreateTicket(self)] if self.client is not None else []

    async def close(self) -> None:
        if self.client is not None:
            await self.client.close()

    def match(self, text: str) -> str | tuple[str, str, bool] | None:
        words = " ".join(text.split())
        if m := _CREATE.fullmatch(words):  # the raw words: "please" or "ARVEX" inside a title stay in it
            said = _TAIL.sub("", _CONNECTOR.sub("", m["rest"], count=1))
            if said.casefold() in ("", "that", "this", "it"):
                return ("create", "", False)
            return ("create", clean_title(said), True)
        t = _plain(text)
        if _PRS.fullmatch(t):
            return "prs"
        if _TICKETS.fullmatch(t):
            return "tickets"
        return None

    def tier_for(self, request: object) -> Tier:
        return Tier.SAFE if request in ("prs", "tickets") else Tier.CONFIRM  # creating a ticket is the owner's call

    async def run(self, ctx: SkillContext, request: str | tuple[str, str, bool]) -> str:
        if self.client is None:
            return NOT_SET_UP
        if not isinstance(request, str):
            return await self._create(ctx, request[1], request[2])
        try:
            return await (self._prs() if request == "prs" else self._tickets())
        except GiteaError as exc:
            return BAD_TOKEN if exc.status in (401, 403) else UNREACHABLE

    async def _pages(self, path: str, params: dict[str, Any]) -> tuple[list[dict], bool]:
        """Up to MAX_PAGES pages of `path`, and whether there may be more. Raises GiteaError.
        After a full first page the rest are read side by side: one by one is seconds of silence."""
        async def page(n: int) -> list:
            batch = await self.client.call("GET", path, {**params, "limit": GITEA_PAGE, "page": n})
            if not isinstance(batch, list):
                raise GiteaError(None)
            return batch

        batches = [await page(1)]
        if len(batches[0]) >= GITEA_PAGE:
            batches += await asyncio.gather(*(page(n) for n in range(2, MAX_PAGES + 1)))
        return [i for batch in batches for i in batch if isinstance(i, dict)], len(batches[-1]) >= GITEA_PAGE

    async def _prs(self) -> str:
        prs, more = await self._pages("/pulls", {"state": "open"})
        checked = [(i, (p.get("head") or {}).get("sha")) for i, p in enumerate(prs[:GITEA_STATUS_PRS])]
        checked = [(i, sha) for i, sha in checked if sha]
        states = await asyncio.gather(*(self.client.call("GET", f"/commits/{sha}/status") for _, sha in checked),
                                      return_exceptions=True)
        for state in states:
            if isinstance(state, BaseException) and not isinstance(state, GiteaError):
                raise state
        red = {i for (i, _), s in zip(checked, states, strict=True)
               if isinstance(s, dict) and ci_red(s)}
        unread = len(prs) - sum(1 for s in states if isinstance(s, dict))
        return prs_line(prs, red, unread, more, self._now())

    async def _tickets(self) -> str:
        issues, more = await self._pages("/issues", {"state": "open", "type": "issues"})
        return tickets_line(issues, more)
