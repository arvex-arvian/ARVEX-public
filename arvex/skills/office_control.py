""""Pause the office", "resume the office", "is the office paused?", "build ticket 123 next" (#277),
"start working" and "queue ticket 932" (#1012).

Steers the AI office on our own Gitea server (since 28 Oct 2026) with no call to Claude:
- pause: puts the `office-paused` label on the open Office ops issue. The office manager starts nothing new while
  any open issue has it (work already running finishes).
- resume: takes `office-paused` off every open issue that has it. It leaves `speed-alarm` alone, and says so.
- status: paused or running, open PRs, tickets in review, and up to two tickets being built by cleaned title.
- steer: puts `priority: high` on an open ticket, which the manager builds first.
- start working: puts `office-queue` on the open Earning tickets (milestone `Earning` or label `earning`) that
  aren't queued, being built or held yet, at most 20 at once with `priority: high` first, and resumes the office
  if it is paused. It never touches `priority: high` itself.
- queue: puts `office-queue` on one open ticket, unless it is already queued, being built or in review.
- "stop topping up the queue" / "start topping up the queue": sets the repo variable `OFFICE_AUTO_QUEUE` to `false` /
  `true` (#1586), which the office's hourly top-up reads.
- "stop clearing needs-info" / "start clearing needs-info": the same for `OFFICE_NEEDS_INFO_SWEEP` (#2373), which the
  top-up's needs-info sweep reads.
- "set the ready target to 30": sets the repo variable `OFFICE_NEEDS_INFO_READY_TARGET` (#2373), the ready tickets
  that sweep fills up to.

Every ticket steered, queued or started this way is remembered as Dilshan's request in `office_requests.json`
(numbers and times only, `arvex/watch/office_requests.py`), so the office alerts tell him when it merges (#1060).

Pausing, resuming, steering, starting and queueing need Dilshan's own voice (Confirm tier, so voice lock holds
them for anyone else). Needs ARVEX_GITEA_TOKEN in .env (a Gitea token that may edit issues); ARVEX_GITEA_URL and
ARVEX_GITEA_REPO default to this PC's server. The only Gitea text ever spoken is ticket titles in the status,
through `clean_title`, which drops anything that looks like a secret; everything else is counts and fixed lines.

Labels, lines and words are in `_office_control_labels`, the actions in `_office_control_actions` and "start
working" in `_office_control_start`; their names are re-exported here.
"""

from __future__ import annotations

import asyncio
import logging
from collections.abc import Callable, Iterable
from datetime import datetime, timezone
from pathlib import Path

from ..tools import Tier
from ..watch.gitea import DEFAULT_REPO, DEFAULT_URL, GiteaClient, GiteaError
from ..watch.office_requests import SAVED_FILE as REQUESTS_FILE
from ..watch.office_requests import remember
from . import Skill, SkillContext, env_str
from ._office_control_actions import OfficeActions
from ._office_control_labels import (  # noqa: F401  (re-exported: callers import them from here)
    _NUMBERS,
    _PAUSE,
    _QUEUE,
    _RESUME,
    _START,
    _STATUS,
    _STEER,
    _SWEEP_OFF,
    _SWEEP_ON,
    _TARGET,
    _TOPUP_OFF,
    _TOPUP_ON,
    ALARM,
    ALARM_LINE,
    AUTO_QUEUE,
    BUSY,
    EARNING,
    EARNING_MILESTONE,
    EARNING_PAGES,
    HELD,
    IN_PROGRESS,
    IN_REVIEW,
    LABEL_COLORS,
    MAX_QUEUE,
    NOT_SET_UP,
    OPS,
    PAGE,
    PAUSED,
    PRIORITY,
    QUEUE,
    UNREACHABLE,
    _names,
    _plain,
    _tickets,
)
from ._office_control_start import OfficeStart

log = logging.getLogger(__name__)


class OfficeControlSkill(OfficeStart, OfficeActions, Skill):
    name = "office_control"

    def __init__(self, client: GiteaClient | None = None, requests_path: Path | None = None,
                 now: Callable[[], datetime] = lambda: datetime.now(timezone.utc)) -> None:
        self.client = client
        self.requests_path = requests_path  # Dilshan's requests, told when merged by the office alerts (#1060)
        self._now = now

    def setup(self, ctx: SkillContext) -> bool:
        if self.requests_path is None:
            db_path = getattr(ctx.settings, "db_path", None)
            self.requests_path = Path(db_path).parent / REQUESTS_FILE if db_path else None
        if self.client is None:
            token = env_str("ARVEX_GITEA_TOKEN", "").strip()
            if token:
                try:
                    self.client = GiteaClient(env_str("ARVEX_GITEA_URL", DEFAULT_URL).strip() or DEFAULT_URL, token,
                                              env_str("ARVEX_GITEA_REPO", DEFAULT_REPO).strip() or DEFAULT_REPO)
                except ValueError as exc:
                    log.warning("Office by voice is off: %s", exc)
        return True  # without a client it still answers, with the "not set up" line

    async def close(self) -> None:
        if self.client is not None:
            await self.client.close()

    def match(self, text: str) -> str | tuple[str, int] | None:
        t = _plain(text)
        if _PAUSE.fullmatch(t):
            return "pause"
        if _RESUME.fullmatch(t):
            return "resume"
        if _STATUS.fullmatch(t):
            return "status"
        if _TOPUP_OFF.fullmatch(t):
            return "topup off"
        if _TOPUP_ON.fullmatch(t):
            return "topup on"
        if _SWEEP_OFF.fullmatch(t):
            return "sweep off"
        if _SWEEP_ON.fullmatch(t):
            return "sweep on"
        if m := _TARGET.fullmatch(t):
            return ("target", int(m.group(1)))
        if m := _STEER.fullmatch(t):  # before _QUEUE: "work on ticket 932 next" still means priority
            return ("steer", int(next(g for g in m.groups() if g)))
        if _START.fullmatch(t):
            return "start"
        if m := _QUEUE.fullmatch(t):
            return ("queue", int(next(g for g in m.groups() if g)))
        return None

    def tier_for(self, request: object) -> Tier:
        return Tier.SAFE if request == "status" else Tier.CONFIRM  # changing the office is the owner's call

    async def run(self, ctx: SkillContext, request: str | tuple[str, int]) -> str:
        if self.client is None:
            return NOT_SET_UP
        try:
            if request == "pause":
                return await self.pause()
            if request == "resume":
                return await self.resume()
            if request == "status":
                return await self.status()
            if request == "start":
                return await self.start()
            if request in ("topup off", "topup on"):
                return await self.auto_queue(request == "topup on")
            if request in ("sweep off", "sweep on"):
                return await self.needs_info_sweep(request == "sweep on")
            if request[0] == "target":
                return await self.ready_target(request[1])
            if request[0] == "queue":
                return await self.queue(request[1])
            return await self.steer(request[1])
        except GiteaError as exc:
            if exc.status in (401, 403):
                return "The office's server turned my token down. Check ARVEX_GITEA_TOKEN."
            return UNREACHABLE

    async def _remember(self, numbers: Iterable[int]) -> None:
        """Note the tickets Dilshan asked for (numbers and times only). A failed save never changes the reply."""
        numbers = list(numbers)
        if self.requests_path is None or not numbers:
            return
        try:
            await asyncio.to_thread(remember, self.requests_path, numbers, self._now())
        except OSError as exc:
            log.warning("Couldn't save the office requests (%s); their merges won't be told.", type(exc).__name__)
