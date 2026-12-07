"""What an update check or attempt comes back with (#1304), split out of `arvex/update.py` (#1731).

Only stdlib, like `update.py`: the out-of-process step (arvex/updater.py) imports it while ARVEX is closed.
`from arvex.update import X` keeps working for every name here.
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from datetime import datetime
from enum import Enum

_SAFE_NAME = re.compile(r"[A-Za-z0-9._ -]{1,40}")


class Refusal(str, Enum):
    """Why an update was not done. Fixed words: safe to log, store and speak."""

    NOT_ON_MAIN = "not_on_main"
    LOCAL_COMMITS = "local_commits"
    TRACKED_EDITS = "tracked_edits"
    UNTRACKED_IN_THE_WAY = "untracked_in_the_way"
    FETCH_FAILED = "fetch_failed"
    GIT_FAILED = "git_failed"
    BUSY = "busy"

    @property
    def spoken(self) -> str:
        return _SPOKEN[self]


_SPOKEN = {
    Refusal.NOT_ON_MAIN: "this copy isn't on the main branch",
    Refusal.LOCAL_COMMITS: "this copy has changes of its own that aren't on main",
    Refusal.TRACKED_EDITS: "some of my files here have been edited",
    Refusal.UNTRACKED_IN_THE_WAY: "one of your own folders is in the way",
    Refusal.FETCH_FAILED: "I couldn't reach the server",
    Refusal.GIT_FAILED: "I couldn't read the state of this copy",
    Refusal.BUSY: "I'm in the middle of something",
}


@dataclass(frozen=True)
class UpdateStatus:
    head: str | None  # short sha of the running copy; None = couldn't read it
    target: str | None  # short sha of origin/main; None = unknown
    behind: int | None  # commits on origin/main the copy lacks; None = UNKNOWN
    oldest_missing_at: datetime | None  # when the oldest missing commit was made (UTC)
    checked_at: datetime
    fetched: bool  # False: the count comes from the last fetch, which may be old


@dataclass(frozen=True)
class UpdateResult:
    outcome: str  # "updated", "refused:<Refusal>", "deps_failed", "merge_failed"
    from_sha: str | None
    to_sha: str | None

    @property
    def ok(self) -> bool:
        return self.outcome == "updated"


def blocking_names(names: list[str], limit: int = 2) -> str:
    """The folders in the way, as plain words for a spoken line. Odd names are left out, never spoken."""
    safe = [n for n in names if _SAFE_NAME.fullmatch(n)][:limit]
    return " and ".join(safe)
