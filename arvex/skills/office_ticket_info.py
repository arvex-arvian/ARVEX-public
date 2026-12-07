""""What is ticket 1702?": one ticket's title and where it stands, from our own Gitea (#1720).

Two sentences: "Ticket 1702: voice tickets. It's being built, and PR 1745 is open with green checks."
Stage, first that fits: done (closed, with the date), waiting on Dilshan (`needs-info` / `blocked`), being built
(`in-progress`), in review (`in-review`, or an open PR that names it), queued (`office-queue`), open and not queued.
The PR is the newest open one on the branch `office/issue-N`, else with `#N` in its title. Its checks are red when a
`CI / ...` check failed (the rule of "open PRs"), green when every one passed, otherwise still running.

GET only, no Claude, Safe tier: anyone can ask. At most 3 reads, one after another and only as many as the answer
needs: the ticket (1), the open PRs when the ticket is open (2), and that PR's commit status (3). Gitea's PR list
carries no check results, so the third read can't be left out. All of them share one LOOKUP_BUDGET, but the
checks read always gets at least CHECKS_FLOOR (#2209), so slow first reads don't skip it. A PR list or
checks read that fails still gives the stage. Bodies and comments are never read, and a title is never logged.
"""

from __future__ import annotations

import asyncio
import logging
import re
import time
from collections.abc import Callable
from datetime import datetime, timezone
from functools import partial
from typing import Any

from ..devmode import dev_intent
from ..watch.gitea import DEFAULT_REPO, DEFAULT_URL, GiteaClient, GiteaError
from . import Skill, SkillContext, env_str
from .office_control import NOT_SET_UP, QUEUE, UNREACHABLE, _plain
from .office_status import BLOCKED_ANY, IN_PROGRESS, IN_REVIEW, _labels
from .office_ticket_pr import checks_of, pr_for
from .office_tickets_create import BAD_TOKEN
from .office_tickets_lines import _short

log = logging.getLogger(__name__)

LOOKUP_BUDGET = 1.5  # seconds for all the reads; plus CHECKS_FLOOR at most 1.8 s, so the first word comes within 2 s
CHECKS_FLOOR = 0.3  # the checks read always gets this much, even when slow earlier reads used the budget (#2209)
NOT_FOUND = "I can't find ticket {n}."
IS_A_PR = "{n} is a pull request, not a ticket."
_ASK = r"(?:whats|what is|wheres|where is|tell me about|(?:whats |what is )?(?:the )?status (?:of|on))"
_ASK_TICKET = re.compile(_ASK + r" (?:the )?(?:ticket|issue) (?:number )?(\d{1,6})(?: about| at)?")
_GROUPS = re.compile(r"(?<=\d),(?=\d{3}\b)")  # Whisper writes "1,702"


class OfficeTicketInfoSkill(Skill):
    name = "office_ticket_info"
    order = 45  # next to office_tickets, before the web (90) and apps (100) skills

    def __init__(self, client: GiteaClient | None = None,
                 now: Callable[[], datetime] = lambda: datetime.now(timezone.utc),
                 clock: Callable[[], float] = time.monotonic) -> None:
        self.client = client
        self._now = now
        self._clock = clock

    def setup(self, ctx: SkillContext) -> bool:
        if self.client is None:
            token = env_str("ARVEX_GITEA_TOKEN", "").strip()
            if token:
                try:
                    self.client = GiteaClient(env_str("ARVEX_GITEA_URL", DEFAULT_URL).strip() or DEFAULT_URL, token,
                                              env_str("ARVEX_GITEA_REPO", DEFAULT_REPO).strip() or DEFAULT_REPO,
                                              timeout=LOOKUP_BUDGET)
                except ValueError as exc:
                    log.warning("Ticket questions are off: %s", exc)
        return True  # without a client it still answers, with the "not set up" line

    async def close(self) -> None:
        if self.client is not None:
            await self.client.close()

    def match(self, text: str) -> int | None:
        text = _GROUPS.sub("", text)
        dev = dev_intent(text)  # developer mode's ticket_status phrases ("is ticket 274 done?") are this command
        if dev is not None and dev.intent == "ticket_status":
            return dev.ticket
        m = _ASK_TICKET.fullmatch(_plain(text))
        return int(m[1]) if m else None

    async def run(self, ctx: SkillContext, request: int) -> str:
        if self.client is None:
            return NOT_SET_UP
        deadline = self._clock() + LOOKUP_BUDGET
        try:
            return await self._answer(request, deadline)
        except GiteaError as exc:
            if exc.status == 404:
                return NOT_FOUND.format(n=request)
            return BAD_TOKEN if exc.status in (401, 403) else UNREACHABLE

    async def _get(self, deadline: float, path: str, params: dict[str, Any] | None = None) -> Any:
        """One read, within what is left of the budget. Raises GiteaError (status None when it ran out)."""
        left = deadline - self._clock()
        if left <= 0:
            raise GiteaError(None)
        try:
            return await asyncio.wait_for(self.client.call("GET", path, params), left)
        except asyncio.TimeoutError:
            raise GiteaError(None) from None

    async def _answer(self, n: int, deadline: float) -> str:
        issue = await self._get(deadline, f"/issues/{n}")
        if not isinstance(issue, dict):
            raise GiteaError(None)
        if issue.get("pull_request"):
            return IS_A_PR.format(n=n)
        title = _short(issue.get("title"))
        head = f"Ticket {n}: {title}." if title else f"Ticket {n}."
        if issue.get("state") == "closed":
            return f"{head} It's done{self._closed_on(issue)}."
        labels = _labels(issue)
        get = partial(self._get, deadline)
        pr = await pr_for(get, n)
        if labels & BLOCKED_ANY:
            stage = "It's waiting on you"
        elif IN_PROGRESS in labels:
            stage = "It's being built"
        elif pr or IN_REVIEW in labels:
            stage = "It's in review"
        elif QUEUE in labels:
            stage = "It's queued"
        else:
            stage = "It's open and not queued"
        if pr is None:
            return f"{head} {stage}."
        checks_get = partial(self._get, max(deadline, self._clock() + CHECKS_FLOOR))  # a floor, not a skip
        return f"{head} {stage}, and PR {pr['number']} is open{await checks_of(checks_get, pr)}."

    def _closed_on(self, issue: dict) -> str:
        try:
            when = datetime.fromisoformat(str(issue.get("closed_at")).replace("Z", "+00:00"))
        except ValueError:
            return ""
        year = "" if when.year == self._now().year else f" {when.year}"
        return f", closed on {when.day} {when:%B}{year}"
