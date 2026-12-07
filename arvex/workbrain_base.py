"""The work brain's constants, limits, errors and `claude` command lines (#964, #975), moved from workbrain.py
(#1729)."""

from __future__ import annotations

import re
import shutil
from collections.abc import Awaitable, Callable
from dataclasses import dataclass

from .config import PROJECT_ROOT
from .skills.run_command import clean_env

TIMEOUT = 240.0
LOCK_WAIT = 60.0
MAX_SYSTEM = 8000
MAX_STDOUT = 200_000
STDERR_TAIL = 2048
SIGNED_OUT_BACKOFF = 30 * 60.0
RATE_LIMIT_BACKOFF = 60 * 60.0
WORK_DIR = PROJECT_ROOT / "data" / "work_brain"
_STRIPPED = re.compile(r"^(?:ANTHROPIC_|CLAUDE_CODE_|ARVEX_)", re.IGNORECASE)
_RATE = re.compile(r"rate|usage limit|limit reached", re.IGNORECASE)

WEB_TOOLS = "WebSearch,WebFetch"
WEB_DENIED = "Bash,Edit,Write,NotebookEdit,Read,Glob,Grep,Task"
WEB_MAX_TURNS = 15
WEB_SEARCH_USD = 0.01  # the API's web search: $10 per 1,000 searches, on top of tokens
WEB_FETCH_BETA = "web-fetch-2025-09-10"
WEB_PAUSES = 3  # the API stops a long server-tool loop with "pause_turn"; it is continued at most this often

# (system, user, max_tokens) -> (text, usage). The wrapper records api/work in the ledger itself.
ApiGenerate = Callable[[str, str, int], Awaitable[tuple[str, object]]]


@dataclass(frozen=True)
class WebLimits:
    """What a web run may do. A constant in code: never built from `.env`, voice or model output."""

    domains: tuple[str, ...] = ("fiverr.com", "www.upwork.com", "gumroad.com", "www.producthunt.com")
    max_searches: int = 5
    max_fetches: int = 8
    max_page_tokens: int = 8000  # the API's web_fetch max_content_tokens
    max_timeout: float = 240.0  # one Max run, also min()'d with the Max minutes left today
    # The whole web run: the lock wait, Max, then the API in whatever is left. It stays under the autopilot
    # routine's RUN_TIMEOUT (600 s), so a slow or late-failing Max run still leaves the API at least 4 minutes.
    timeout: float = 540.0


WEB_LIMITS = WebLimits()

# (system, user, max_tokens, limits) -> text. Raises WorkBrainUnavailable("no web") when the tools are refused.
ApiWebGenerate = Callable[[str, str, int, WebLimits], Awaitable[str]]


class WorkBrainUnavailable(RuntimeError):
    """Neither Max nor the API can run the job. The message is the one-word reason."""


class _MaxFailed(Exception):
    def __init__(self, reason: str) -> None:
        super().__init__(reason)
        self.reason = reason


def child_env(environ: dict[str, str] | None = None) -> dict[str, str]:
    """The environment for `claude`: no secrets, no ANTHROPIC_/CLAUDE_CODE_/ARVEX_ names, plus ARVEX_CLAUDE_JOB=1
    so the Stop hook doesn't announce a background run."""
    env = {k: v for k, v in clean_env(environ).items() if not _STRIPPED.match(k)}
    env["ARVEX_CLAUDE_JOB"] = "1"
    return env


def build_argv(claude: list[str], system: str) -> list[str]:
    """A fixed list. The prompt goes on stdin; only `system`, a constant from code, is an argument."""
    argv = [*claude, "-p", "--output-format", "json", "--tools", "", "--strict-mcp-config",
            "--no-session-persistence", "--max-turns", "1"]
    return [*argv, "--system-prompt", system] if system else argv


def build_web_argv(claude: list[str], system: str, limits: WebLimits) -> list[str]:
    """Web read tools only: `--tools` is the hard boundary, the deny list and `dontAsk` a second layer, and
    WebFetch is allowed on `limits.domains` alone. The prompt goes on stdin; `system` is a constant from code."""
    allowed = ",".join(["WebSearch", *(f"WebFetch(domain:{d})" for d in limits.domains)])
    return [*claude, "-p", "--output-format", "json", "--tools", WEB_TOOLS, "--allowedTools", allowed,
            "--disallowedTools", WEB_DENIED, "--permission-mode", "dontAsk", "--strict-mcp-config",
            "--setting-sources", "", "--no-session-persistence", "--max-turns", str(WEB_MAX_TURNS),
            "--system-prompt", system]


def check_system(system: str) -> str:
    system = system.strip()
    if system.startswith("-") or len(system) > MAX_SYSTEM:
        raise ValueError("the system prompt must be a short constant that doesn't start with '-'")
    return system


class _Done:
    def __init__(self, text: str) -> None:
        self.text = text


def find_claude() -> list[str] | None:
    found = shutil.which("claude")
    return [found] if found else None
