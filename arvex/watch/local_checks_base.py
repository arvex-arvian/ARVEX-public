"""The office's local check (#1378): its names, ids, limits and what one check read.

Split out of `local_checks.py` (#1765), which re-exports every name here. Ids name a runner or a key of
`RESTARTABLE` only; the settings file's text and values never reach here, only whether it parsed and which of
`SETTINGS_KEYS` are missing.
"""

from __future__ import annotations

import re
from collections.abc import Iterable, Mapping
from dataclasses import dataclass
from datetime import datetime, timedelta
from typing import Final

from .self_checks import RUNNER_NAME, RunnerSeen

# The top-level keys the office settings file must have: the permission rules and the safety hook (#1378).
SETTINGS_KEYS: Final = ("permissions", "hooks")
FEED_STALE_AFTER: Final = timedelta(minutes=5)  # the feed writes every 60 s: one slow fetch doesn't trip it
HQ_STALE_AFTER: Final = timedelta(minutes=20)  # HQ's data.json is rebuilt every 10 minutes (#1441)
RUNNER_UNSEEN_AFTER: Final = timedelta(minutes=10)
RETIRED_RUNNERS: Final = frozenset({"DILSHAN"})  # an old row in Gitea's table; nothing runs on it (#1376)
RETRY_RESTART_AFTER: Final = timedelta(minutes=30)
FEED: Final = "feed"
# What the alarm may start, and the scheduled task that starts it. Nothing outside this list is ever run.
RESTARTABLE: Final[Mapping[str, str]] = {
    FEED: "ARVEX bug watch feed",
    "DILSHAN-2": "ARVEX runner 2",  # same names as scripts/office-pc/docker_guard.py, which stops them for real
    "DILSHAN-3": "ARVEX runner 3",
}
SETTINGS_INVALID: Final = "settings_invalid"
SETTINGS_KEYS_MISSING: Final = "settings_keys"
FEED_STALE: Final = "feed_stale"
HQ_STALE: Final = "hq_stale"
MAX_NAMES: Final = 6  # names in one line of a push

_ID: Final = re.compile(rf"settings_invalid|settings_keys|feed_stale|hq_stale|runner_unseen:{RUNNER_NAME.pattern}"
                        rf"|restart_failed:(?:{'|'.join(re.escape(k) for k in RESTARTABLE)})")


class _LocalIds:
    """The ids the saved state may hold."""

    def __contains__(self, cid: object) -> bool:
        return isinstance(cid, str) and _ID.fullmatch(cid) is not None


LOCAL_IDS: Final = _LocalIds()


@dataclass(frozen=True)
class SettingsFacts:
    """What the settings file says about itself. `missing` holds names from SETTINGS_KEYS only."""

    valid: bool
    missing: tuple[str, ...] = ()


@dataclass(frozen=True)
class LocalSnapshot:
    """What one local check read. None means that part couldn't be read (or isn't on this PC)."""

    settings: SettingsFacts | None = None
    feed_at: datetime | None = None  # when the feed's events.json last changed
    runners: tuple[RunnerSeen, ...] | None = None  # from Gitea's database
    gitea_up: bool = True  # Gitea down: no runner can check in, so the runners are UNKNOWN and none is restarted
    hq_at: datetime | None = None  # when HQ's data.json last changed; None with hq_missing False: not watched here
    hq_missing: bool = False  # data.json is watched but can't be read: that is stale, not unknown (#1441)


def _minutes(delta: timedelta) -> int:
    return max(0, int(delta.total_seconds() // 60))


def _mask(missing: Iterable[str]) -> int:
    """The missing keys as one number for `Problem.count`: a bit per SETTINGS_KEYS entry."""
    return sum(1 << i for i, key in enumerate(SETTINGS_KEYS) if key in missing)


def missing_keys(mask: int) -> list[str]:
    return [key for i, key in enumerate(SETTINGS_KEYS) if mask & (1 << i)]
