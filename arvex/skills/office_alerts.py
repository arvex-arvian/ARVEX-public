"""Office alerts: ARVEX watches the office on its own and tells Dilshan when it is stuck (#1022).

On by default (Dilshan asked ARVEX to act on its own). Every two minutes it reads our Gitea, GET only, with the
same ARVEX_GITEA_TOKEN as `office_control`, and runs the office watchdog's checks (arvex/watch/office_checks.py):
merges stopped or slow, the test queue long or stuck, approved PRs not merged, PRs clashing with main, a test
runner offline for five minutes. No Claude call. Each poll sends at most one alert through `Notifier.notify`, so
it is spoken at the PC, pushed when Dilshan is away, held in quiet hours unless urgent, and the notifier's hourly
limits apply.

One alert per problem per hour, also across a restart: `data/office_alerts.json` keeps the mode, check ids and
times only, never Gitea text. A problem that clears is forgotten quietly once its hour is up, so its next time
after that is news. When Gitea can't be read, nothing trips and nothing clears, and the poller backs off quietly.

In "all" mode the same poll also tells Dilshan when his own request is ready (#1060): a merged PR that names a
ticket he steered, queued or started by voice ("Your request is ready: ticket 1022 is merged."). Ticket numbers
only, never a title; each is told once, also across a restart (`arvex/watch/office_requests.py`). Off and
"only urgent" tell none of them.

Split (#1751): the poller is in `_office_alerts_poll.py`, the words in `_office_alerts_words.py`; re-exported here.
"""

from __future__ import annotations

import asyncio
import logging
from collections.abc import Awaitable, Callable
from datetime import datetime, timezone
from pathlib import Path

from ..notify import Urgency
from ..watch.gitea import DEFAULT_REPO, DEFAULT_URL, GiteaClient
from ..watch.office_checks import OfficeSnapshot, alert_text, run_checks
from ..watch.office_read import GITEA_DB, PARTS, read_office  # noqa: F401  (PARTS: re-exported)
from ..watch.office_requests import SAVED_FILE as REQUESTS_FILE
from ..watch.office_requests import give_back, ready_line, take_ready  # noqa: F401  (give_back: re-exported)
from ..watch.office_state import (  # noqa: F401  (REPEAT_AFTER, check_state, decide: the moved helpers, re-exported)
    REPEAT_AFTER,
    Mode,
    _iso,
    check_state,
    decide,
    fresh_state,
    load_state,
)
from . import Skill, SkillContext, env_str
from ._office_alerts_poll import (  # noqa: F401  (the moved poller, re-exported)
    _LIMITED,
    MAX_BACKOFF,
    POLL_SECONDS,
    OfficeAlertsPoller,
    _log_failure,
)
from ._office_alerts_words import (  # noqa: F401  (the moved command words and replies, re-exported)
    _ALREADY,
    _MAX_WORDS,
    _OFF,
    _ON,
    _REPLIES,
    _STATUS,
    _STATUS_REPLIES,
    _URGENT,
)
from .github import _plain
from .office_control import NOT_SET_UP
from .office_updates import save_state  # noqa: F401  (re-exported)

log = logging.getLogger(__name__)

CALL_TIMEOUT = 2.5  # seconds per call; the five calls of one poll run together
NOTIFY_TIMEOUT = 60.0  # the notifier waits for ARVEX to be idle before it speaks
BUDGET = "office"  # the notifier's own hourly phone budget for normal office alerts (ntfy first when away)
SAVED_FILE = "office_alerts.json"


# -- the skill

class OfficeAlertsSkill(OfficeAlertsPoller, Skill):
    name = "office_alerts"

    def __init__(self, state_path: Path | None = None,
                 now: Callable[[], datetime] = lambda: datetime.now(timezone.utc),
                 sleep: Callable[[float], Awaitable[None]] = asyncio.sleep,
                 requests_path: Path | None = None) -> None:
        self.gitea: GiteaClient | None = None
        self.runner_db: Path | None = None  # Gitea's database, for the runners' labels only (#1334)
        self.state_path = state_path
        self.requests_path = requests_path  # the tickets Dilshan asked for by voice (office_control, #1060)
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
        token = env_str("ARVEX_GITEA_TOKEN", "").strip()
        if token:
            try:
                self.gitea = GiteaClient(env_str("ARVEX_GITEA_URL", DEFAULT_URL).strip() or DEFAULT_URL, token,
                                         env_str("ARVEX_GITEA_REPO", DEFAULT_REPO).strip() or DEFAULT_REPO,
                                         timeout=CALL_TIMEOUT)  # opens no connection until it is used
            except ValueError as exc:
                log.warning("Office alerts can't use Gitea: %s", exc)
        self.runner_db = Path(env_str("ARVEX_GITEA_DB", "").strip() or GITEA_DB)  # not there: every job counts
        if self.state_path is None:
            db_path = getattr(ctx.settings, "db_path", None)
            self.state_path = Path(db_path).parent / SAVED_FILE if db_path else None
        if self.requests_path is None:
            db_path = getattr(ctx.settings, "db_path", None)
            self.requests_path = Path(db_path).parent / REQUESTS_FILE if db_path else None
        self.state = load_state(self.state_path)
        if self.mode != "off":
            if self.gitea is not None:
                self._ensure_poller()
            else:
                log.info("Office alerts are on but Gitea isn't set up, so nothing is checked")
        return True

    def match(self, text: str) -> str | None:
        t = _plain(text)
        if not t or len(t.split()) > _MAX_WORDS:
            return None
        for kind, pattern in (("all", _ON), ("urgent", _URGENT), ("off", _OFF), ("status", _STATUS)):
            if pattern.fullmatch(t):
                return kind
        return None

    async def run(self, ctx: SkillContext, request: str) -> str:
        """Answers at once, with no network: switches the mode, saves it and starts or stops the poller."""
        if request == "status":
            return NOT_SET_UP if self.gitea is None and self.mode != "off" else _STATUS_REPLIES[self.mode]
        if request != "off" and self.gitea is None:
            return NOT_SET_UP
        if request == self.mode:
            return _ALREADY[request]
        self._generation += 1
        self.state["mode"] = request
        self.interval = POLL_SECONDS
        await self._save()
        if request == "off":
            task, self._task = self._task, None
            if task is not None:
                task.cancel()
        else:
            self._ensure_poller()
        return _REPLIES[request]

    async def tick(self) -> str | None:
        """One poll: tell what is newly wrong. Returns the alert sent, or None. Never speaks an error."""
        notifier = self._ctx.notifier
        if self.mode == "off" or self.gitea is None or notifier is None:
            return None  # the notifier is attached after skills start; wait rather than lose an alert
        mode, generation = self.mode, self._generation
        snapshot, failed = await read_office(self.gitea, self.runner_db)
        if generation != self._generation:
            return None  # the mode changed while Gitea answered: the next poll starts afresh
        self._track_failures(failed)
        if snapshot.unreadable():
            return None  # can't read the office: say nothing, change nothing
        now = self._now()
        quiet = bool(getattr(notifier, "quiet_now", lambda: False)())
        tell, self.state = decide(run_checks(snapshot, now), self.state, mode, now, quiet)
        self.state["last_ok"] = _iso(now)
        await self._save()  # saved before telling: a crash mid-line never tells it twice
        if generation != self._generation:  # turned off or changed while saving: stay quiet
            return None
        ready = await self._take_ready(snapshot, mode, now)
        if generation != self._generation:
            await self._give_back(ready, now)  # turned off or changed meanwhile: stay quiet, tell it later
            return None
        if not (tell or ready):
            return None
        text = " ".join(([alert_text(tell)] if tell else []) + ([ready_line(list(ready))] if ready else []))
        urgency = Urgency.URGENT if any(p.urgent for p in tell) else Urgency.NORMAL
        try:
            await asyncio.wait_for(notifier.notify(text, urgency, budget=BUDGET), NOTIFY_TIMEOUT)
        except Exception as exc:  # noqa: BLE001 - problems are saved as told already
            log.warning("An office alert could not be sent (%s)", type(exc).__name__)
            await self._give_back(ready, now)  # a ready event happens only once: told on the next poll instead
        return text

    async def _take_ready(self, snapshot: OfficeSnapshot, mode: Mode, now: datetime) -> dict[int, datetime]:
        """Dilshan's requested tickets a merged PR names now (#1060), taken out of the saved list so each is told
        once. Only in "all" mode: "only urgent" leaves them waiting, and so does a merged list we couldn't read."""
        if mode != "all" or snapshot.merged is None or self.requests_path is None:
            return {}
        try:
            return await asyncio.to_thread(take_ready, self.requests_path, snapshot.merged, now)
        except OSError as exc:  # nothing was taken: told on a later poll instead of twice
            log.warning("Couldn't read the office requests (%s)", type(exc).__name__)
            return {}
