"""Any wording for a command (#926): a local fuzzy pass, then a quick Claude Haiku pass.

`Assistant._reply` asks this only when no built-in command, skill or job command took what was said, and
never for a guest voice or an unsure transcript (those turns return before it). Each routable command is a
`Target`: the built-ins here (screens, sleep, stop), and the ones skills declare in `Skill.targets`.

1. Local pass: the words are normalised (fillers, plurals, a few command-word mishears) and scored with
   `difflib` against every target's `examples`. A clear winner routes with no network call.
2. Haiku pass: only when the local pass is unsure, the Haiku pass is on, the words look like a command
   (short, a command word, not a question or "I ...") and the monthly cap allows it. One forced tool call
   picks `{command, args, confidence}` from the targets' names, descriptions and args, under a hard 0.4 s cap.

Anything unsure, slow or failed goes to the brain with the original words, as before. Whatever is picked runs
through the command's own path (its matcher, voice lock and confirm, or `brain.call_tool`). The log gets the
command name, the pass, the confidence and the time, never the words.

`ARVEX_COMMAND_ROUTER=off` turns both passes off. "Stop guessing commands" turns the Haiku pass off and is
saved in data/command_router.json (delete the file to go back to the default).
"""

from __future__ import annotations

import asyncio
import logging
import time
from typing import Any

from .config import _env_str

# The router moved to intent_<part>.py in #1728; every name other code imports is re-exported here.
# `_current`, `current()` and `route()` stay here, so tests that set `intent._current` still reach them.
from .intent_base import (  # noqa: F401
    BUILTIN_TARGETS,
    CAP_TIMEOUT,
    DEFAULT_MODEL,
    ENV,
    FAILED,
    FREE_SLOT_PENALTY,
    HAIKU,
    HAIKU_ACT,
    HAIKU_MAX_TOKENS,
    HAIKU_TIMEOUT,
    LOCAL,
    LOCAL_ACT,
    LOCAL_FLOOR,
    LOCAL_MARGIN,
    MAX_SLOT_WORDS,
    MAX_WORDS,
    MODEL_ENV,
    NONE,
    SETTING_PATH,
    TIMED_OUT,
    Resolved,
    Routed,
    Target,
    fill,
    targets_for,
)
from .intent_haiku import ROUTE_TOOL_NAME, ROUTER_SYSTEM, route_haiku, valid_args  # noqa: F401
from .intent_local import route_local  # noqa: F401
from .intent_setting import GuessedCommand, RouterSetting, env_enabled  # noqa: F401
from .intent_slots import parse_percent, parse_seconds  # noqa: F401
from .intent_words import learn_words, looks_like_command, normalise  # noqa: F401
from .spendcap import OVER

log = logging.getLogger(__name__)

_current: RouterSetting | None = None


def current() -> RouterSetting:
    """The setting ARVEX uses, loaded on first use."""
    global _current
    if _current is None:
        model = _env_str(MODEL_ENV, DEFAULT_MODEL).strip() or DEFAULT_MODEL
        _current = RouterSetting(SETTING_PATH, env_enabled(), model)
    return _current


# ------------------------------------------------------------------ both passes


async def route(text: str, targets: list[Target], setting: RouterSetting, client: Any = None,
                spend_cap: Any = None, haiku_ok: bool = True) -> Routed:
    """The command `text` means, or `how` none. Logs the name, pass, confidence and time, never the words.
    `haiku_ok` False keeps the turn to the local pass, as when the brain wouldn't ask Claude first either."""
    started = time.perf_counter()
    if not setting.enabled or not targets or not looks_like_command(text):
        return Routed()
    routed, sure = route_local(text, targets)
    if (not sure and haiku_ok and setting.haiku and client is not None and looks_like_command(text, strong=True)
            and await _budget_allows(spend_cap)):
        left = HAIKU_TIMEOUT - (time.perf_counter() - started)  # the whole router stays inside the cap
        if left > 0.05:
            routed = await route_haiku(text, targets, client, setting.model, timeout=left, spend_cap=spend_cap)
    routed.ms = int((time.perf_counter() - started) * 1000)
    log.info("Command router: %s via %s (%.2f, %d ms)", routed.name, routed.how, routed.confidence, routed.ms)
    return routed


async def _budget_allows(spend_cap: Any) -> bool:
    """False once the monthly cap is reached, or when it can't be read in time: then the brain decides."""
    if spend_cap is None:
        return True
    try:
        return await asyncio.wait_for(spend_cap.state(), CAP_TIMEOUT) != OVER
    except asyncio.TimeoutError:
        log.info("Command router: the spend cap was slow to read; Haiku skipped this turn")
    except Exception as exc:  # noqa: BLE001 - never stops a turn; it only skips the Haiku pass
        log.warning("Command router: the spend cap couldn't be read (%s)", type(exc).__name__)
    return False
