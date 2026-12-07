"""The work brain (#964): big work drafts through Claude Code on the Max plan, with a daily cap, else the API.

`WorkBrain.run(prompt, system=...)` runs `claude -p` in text-only mode (no tools, no web, no file edits) with the
prompt on stdin, never on the command line. The child gets `clean_env()` minus every `ANTHROPIC_*`,
`CLAUDE_CODE_*` and `ARVEX_*` name, so it never sees ARVEX's keys or tokens. One Max run at a time. The caps
(`ARVEX_MAX_JOBS_PER_DAY`, `ARVEX_MAX_MINUTES_PER_DAY`) are counted from the usage ledger (#962, source `max`,
kind `work`, local day), so a restart doesn't reset them. When Max can't run the job (off, cap, missing, busy,
signed out, rate limited, timeout, bad JSON) it falls back to the API with one log line, and raises
`WorkBrainUnavailable` when the API is off too.

`WorkBrain.run_web(prompt, system=..., limits=WebLimits())` (#975) is the one mode with tools: web *read* tools only.
On Max the child gets `--tools WebSearch,WebFetch` (the hard boundary), WebFetch allowed on a fixed list of domains,
a deny list for every file and shell tool, `dontAsk`, no settings files and no MCP. The API fallback uses the
server-side `web_search` and `web_fetch` tools with `max_uses` and the same domains, after the monthly spend cap
(`arvex/spendcap.py`) says yes. The domain list is a constant in code, never from `.env`, voice or model output.

The text returned is untrusted: callers save or speak it, never run it or feed it back as instructions.
Nothing calls this yet; #965 moves the shop, Shorts, ideas and summary drafts onto it.

Split by #1729: constants and command lines in `workbrain_base.py`, the caps and Max runs in `workbrain_max.py`,
the API fallbacks in `workbrain_api.py`. Every name that moved is imported back here.
"""

from __future__ import annotations

import asyncio
import logging
import time
from collections.abc import Callable
from datetime import datetime
from pathlib import Path

from .sources import SourceSwitches
from .spendcap import OVER, SpendCap
from .usage import API, MAX, UsageLedger
from .vault.redact import REDACTOR
from .workbrain_api import api_generate, api_web_generate, web_tools  # noqa: F401
from .workbrain_base import (  # noqa: F401
    _RATE,
    _STRIPPED,
    LOCK_WAIT,
    MAX_STDOUT,
    MAX_SYSTEM,
    RATE_LIMIT_BACKOFF,
    SIGNED_OUT_BACKOFF,
    STDERR_TAIL,
    TIMEOUT,
    WEB_DENIED,
    WEB_FETCH_BETA,
    WEB_LIMITS,
    WEB_MAX_TURNS,
    WEB_PAUSES,
    WEB_SEARCH_USD,
    WEB_TOOLS,
    WORK_DIR,
    ApiGenerate,
    ApiWebGenerate,
    WebLimits,
    WorkBrainUnavailable,
    _Done,
    _MaxFailed,
    build_argv,
    build_web_argv,
    check_system,
    child_env,
    find_claude,
)
from .workbrain_max import _MaxRuns

log = logging.getLogger(__name__)


class WorkBrain(_MaxRuns):
    def __init__(self, *, ledger: UsageLedger, switches: SourceSwitches, api: ApiGenerate | None,
                 claude_argv0: list[str] | None, jobs_per_day: int, minutes_per_day: int,
                 timeout: float = TIMEOUT, clock: Callable[[], datetime] = lambda: datetime.now().astimezone(),
                 work_dir: Path = WORK_DIR, environ: dict[str, str] | None = None,
                 api_web: ApiWebGenerate | None = None, spend_cap: SpendCap | None = None) -> None:
        self.ledger = ledger
        self.switches = switches
        self.api = api
        self.api_web = api_web
        self.spend_cap = spend_cap
        self.claude_argv0 = claude_argv0
        self.jobs_per_day = max(0, jobs_per_day)
        self.minutes_per_day = max(0, minutes_per_day)
        self.timeout = timeout
        self.clock = clock
        self.work_dir = work_dir
        self.environ = environ
        self._lock = asyncio.Lock()
        self._mono = time.monotonic
        self._backoff_until = 0.0
        self._today: tuple[object, int, float] = (None, 0, 0.0)  # (day, runs, seconds) in memory: a floor
        self._proc: asyncio.subprocess.Process | None = None

    # --- running -------------------------------------------------------------------------------------------

    async def run(self, prompt: str, *, system: str = "", max_tokens: int = 4000) -> str:
        """The draft for `prompt`: from Max when it can, otherwise from the API. Untrusted text."""
        system = check_system(system)
        reason = await self._try_max(prompt, system)
        if isinstance(reason, _Done):
            return reason.text
        log.info("Work brain: Max not used (%s); using the API", reason)
        if self.api is None or not self.switches.is_on(API):
            raise WorkBrainUnavailable(reason)
        text, _usage = await self.api(system, REDACTOR.scrub(prompt), max_tokens)
        return text

    async def run_web(self, prompt: str, *, system: str, limits: WebLimits = WEB_LIMITS,
                      max_tokens: int = 4000) -> str:
        """Like `run`, with web read tools: Max first, then the API's server-side web tools. Untrusted text."""
        system = check_system(system)
        if not system:
            raise ValueError("a web run needs a system prompt")
        started = self._mono()
        reason = await self._try_max(prompt, system, web=limits)
        if isinstance(reason, _Done):
            return reason.text
        log.info("Work brain: Max not used for a web run (%s); using the API", reason)
        if self.api_web is None or not self.switches.is_on(API):
            raise WorkBrainUnavailable(reason)
        if self.spend_cap is not None and await self.spend_cap.state() == OVER:
            raise WorkBrainUnavailable("spend cap")
        left = limits.timeout - (self._mono() - started)  # the API gets what Max left of the whole run
        if left <= 0:
            raise WorkBrainUnavailable("timeout")
        try:
            return await asyncio.wait_for(self.api_web(system, REDACTOR.scrub(prompt), max_tokens, limits), left)
        except asyncio.TimeoutError:
            raise WorkBrainUnavailable("timeout") from None

    def max_on(self) -> bool:
        return self.switches.is_on(MAX)

    async def try_max(self, prompt: str, *, system: str = "") -> str | None:
        """The draft from Max, or None (with the one log line) when the caller should use its own API call."""
        reason = await self._try_max(prompt, check_system(system))
        if isinstance(reason, _Done):
            return reason.text
        log.info("Work brain: Max not used (%s); using the API", reason)
        return None


def build(settings, client, model: str, ledger: UsageLedger, switches: SourceSwitches) -> WorkBrain:
    return WorkBrain(ledger=ledger, switches=switches, api=api_generate(client, model, ledger) if client else None,
                     claude_argv0=find_claude(), jobs_per_day=settings.max_jobs_per_day,
                     minutes_per_day=settings.max_minutes_per_day,
                     api_web=api_web_generate(client, model, ledger) if client else None,
                     spend_cap=SpendCap.from_env(ledger))


_current: WorkBrain | None = None


def set_work_brain(brain: WorkBrain | None) -> None:
    """Built once at startup next to the brain (main.py), and in tests."""
    global _current
    _current = brain


def current() -> WorkBrain | None:
    return _current


async def work_brain(prompt: str, *, system: str = "", max_tokens: int = 4000) -> str:
    """Run one work draft on the shared WorkBrain. Raises WorkBrainUnavailable before startup built it."""
    if _current is None:
        raise WorkBrainUnavailable("not started")
    return await _current.run(prompt, system=system, max_tokens=max_tokens)
