"""Office updates, read-only: "keep me posted on the office" and ARVEX tells you about merges, approver
verdicts, red checks on main, tickets waiting on you and new releases, by voice or Telegram (#276).

Off by default. Uses the same read-only GITHUB_TOKEN and ARVEX_GITHUB_REPO as the `github` and
`office_status` skills and only GET requests, every two minutes while it is on. Every line goes through
`Notifier.notify` at normal urgency, so quiet hours, presence and the Telegram limit work as for every alert.
Lines are fixed phrases, numbers and at most a title cleaned by `clean_title`; bodies, comments, review text
and logs are never fetched. The mode and what was already told are saved in `data/office_updates.json`
(numbers, ids and times only, never GitHub text), so a restart neither forgets nor repeats.
See docs/design/voice-dev-mode.md §9.

The code lives in the `_office_updates_*` modules next to this one (#1747): the event, its lines and the saved
state in `_events`, one poll's answers to events in `_collect`, the poller in `_poller`. Every name that moved is
imported back here, so `from arvex.skills.office_updates import X` keeps working.
"""

from __future__ import annotations

import asyncio
import json
import logging
import re
from collections.abc import Awaitable, Callable
from datetime import datetime, timezone
from pathlib import Path

from ..watch.github import GitHubClient
from . import Skill, SkillContext, env_str
from ._office_updates_collect import _checks, _labels, _pulls, _release, _waiting, collect  # noqa: F401
from ._office_updates_events import (  # noqa: F401
    _LIMITED,
    _TAG,
    APPROVED_LABEL,
    CALL_TIMEOUT,
    CHANGES_LABEL,
    MAX_BACKOFF,
    MAX_ITEMS,
    MAX_LINES,
    NEEDS_ME_PARTS,
    NOTIFY_TIMEOUT,
    PARTS,
    POLL_SECONDS,
    PULLS_PAGE,
    SAVED_FILE,
    STALE,
    Kind,
    Mode,
    OfficeEvent,
    _iso,
    _join,
    _number,
    _part,
    _time,
    check_state,
    fresh_state,
    line,
    load_state,
    save_state,
    summary,
)
from ._office_updates_poller import _log_failure, _PollerMixin  # noqa: F401
from .github import _NO_ACCESS, _NO_REPO, _REPO, _plain

log = logging.getLogger(__name__)

_ON = re.compile(r"keep me (?:posted|updated) on the office|turn on (?:the )?office updates"
                 r"|start (?:the )?office updates|office updates on")
_NEEDS_ME = re.compile(r"(?:only|just) tell me what needs me|office updates only for what needs me"
                       r"|only office updates that need me")
_OFF = re.compile(r"stop (?:the )?office updates|turn off (?:the )?office updates|no more office updates"
                  r"|mute (?:the )?office updates|office updates off")
_STATUS = re.compile(r"are (?:the )?office updates on|are you keeping me posted on the office")
_MAX_WORDS = 10

_REPLIES = {
    "all": "Right. I'll keep you posted on the office from now on.",
    "needs_me": "Understood. Only red checks on main and tickets waiting on you.",
    "off": "Office updates off.",
}
_ALREADY = {
    "all": "Already keeping you posted.",
    "needs_me": "Already on, just what needs you.",
    "off": "Office updates are already off.",
}
_STATUS_REPLIES = {
    "off": "Office updates are off.",
    "all": "Office updates are on, for everything.",
    "needs_me": "Office updates are on, for things that need you.",
}


# -- the skill

class OfficeUpdatesSkill(_PollerMixin, Skill):
    name = "office_updates"

    def __init__(self, state_path: Path | None = None,
                 now: Callable[[], datetime] = lambda: datetime.now(timezone.utc),
                 sleep: Callable[[float], Awaitable[None]] = asyncio.sleep) -> None:
        self.client: GitHubClient | None = None
        self.has_token = False
        self.state_path = state_path
        self.state = fresh_state()
        self.interval = POLL_SECONDS
        self._now = now
        self._sleep = sleep
        self._ctx = SkillContext()
        self._task: asyncio.Task | None = None
        self._generation = 0  # bumped by every mode change, so a poll already under way is thrown away
        self._failing: set[str] = set()
        self._save_lock = asyncio.Lock()

    @property
    def mode(self) -> Mode:
        return self.state["mode"]

    def setup(self, ctx: SkillContext) -> bool:
        self._ctx = ctx
        token = env_str("GITHUB_TOKEN", "")
        repo = env_str("ARVEX_GITHUB_REPO", "")
        self.has_token = bool(token)
        if token and _REPO.fullmatch(repo):
            self.client = GitHubClient(token, repo, timeout=CALL_TIMEOUT)  # opens no connection until it is used
        elif token:
            log.warning("GITHUB_TOKEN is set but ARVEX_GITHUB_REPO is not owner/name: office updates are off")
        if self.state_path is None:
            db_path = getattr(ctx.settings, "db_path", None)
            self.state_path = Path(db_path).parent / SAVED_FILE if db_path else None
        self.state = load_state(self.state_path)
        if self.mode != "off":
            if self.client is not None:
                self._ensure_poller()
            else:
                log.warning("Office updates are on but GitHub isn't set up, so nothing is checked")
        return True

    async def close(self) -> None:
        task, self._task = self._task, None
        while task is not None and not task.done():  # see pc_health.close (#946)
            task.cancel()
            await asyncio.wait({task}, timeout=0.1)
        if self.client is not None:
            await self.client.close()

    def match(self, text: str) -> str | None:
        t = _plain(text)
        if not t or len(t.split()) > _MAX_WORDS:
            return None
        for kind, pattern in (("all", _ON), ("needs_me", _NEEDS_ME), ("off", _OFF), ("status", _STATUS)):
            if pattern.fullmatch(t):
                return kind
        return None

    async def run(self, ctx: SkillContext, request: str) -> str:
        """Answers at once, with no network: switches the mode, saves it and starts or stops the poller."""
        if request == "status":
            return _STATUS_REPLIES[self.mode]
        if request != "off":  # checked first: a mode saved on before the token went away polls nothing
            if not self.has_token:
                return _NO_ACCESS
            if self.client is None:
                return _NO_REPO
        if request == self.mode:
            return _ALREADY[request]
        self._generation += 1
        self.state["mode"] = request
        self.state["seeded"] = []  # a new mode starts from what is there now, told or not
        self.interval = POLL_SECONDS
        await self._save()
        if request == "off":
            task, self._task = self._task, None
            if task is not None:
                task.cancel()
        else:
            self._ensure_poller()
        return _REPLIES[request]

    async def _save(self) -> None:
        if self.state_path is None:
            return
        text = json.dumps(self.state)
        async with self._save_lock:
            try:
                await asyncio.to_thread(save_state, self.state_path, text)
            except OSError as exc:
                log.warning("Couldn't save the office updates (%s); they last until ARVEX restarts.",
                            type(exc).__name__)
