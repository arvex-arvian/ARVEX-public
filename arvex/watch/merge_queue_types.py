"""The merge queue's constants, types and protocols (#1476), split out of `merge_queue` (#1709)."""

from __future__ import annotations

import re
from collections.abc import Mapping
from dataclasses import dataclass, field
from datetime import datetime, timedelta
from typing import Final, Literal, Protocol

READY: Final = "ready-to-merge"
CLASH: Final = "merge-conflict"
BASE: Final = "main"
PRIORITY: Final[dict[str, int]] = {"priority: high": 0, "priority: medium": 1}  # anything else (low, none) is 2
CI_WAIT: Final = timedelta(minutes=20)  # no ci.yml run on the new head this long: skip it
CI_STUCK: Final = timedelta(hours=2)  # a run still queued or running this long (a dead runner): skip it
GATE_WAIT: Final = timedelta(minutes=15)  # the Approval gate not green this long after the nudge: skip it
SKIPPED_MAX: Final = 200  # entries kept; only open PRs are kept anyway
BRANCH: Final = re.compile(r"[A-Za-z0-9._][A-Za-z0-9._/-]{0,199}")  # never starts with "-": it goes to git

CiState = Literal["none", "queued", "running", "green", "red"]
GateState = Literal["none", "pending", "success", "failure"]
CatchUpResult = Literal["current", "pushed", "conflict", "moved"]
Phase = Literal["idle", "waiting_ci", "waiting_gate"]
Retry = Literal["", "ci", "gate"]  # what brings a skipped PR back at the same head: nothing, ci.yml green, gate green


class ForgeDown(Exception):
    """Gitea or git can't be reached or used, or answered in a shape we can't read. The tick ends, state unchanged."""


@dataclass(frozen=True)
class QueuedPr:
    number: int
    head_sha: str
    branch: str  # the head branch, in this repo
    base: str
    labels: frozenset[str]
    created_at: datetime
    draft: bool = False


@dataclass(frozen=True)
class CatchUp:
    result: CatchUpResult
    head: str  # the PR's head after the catch-up (the new merge commit when pushed)
    main: str  # the main commit it was brought up to


@dataclass(frozen=True)
class Approval:
    """What the approval on a head is. `kind` "held": an APPROVE names this very head already. "carry": an older
    APPROVE still holds and `comment` is the approver comment to post. "no": neither, and `reason` says why."""

    kind: Literal["held", "carry", "no"]
    reason: str = ""
    comment: str = ""


class Forge(Protocol):
    async def open_prs(self) -> list[QueuedPr]: ...  # raises ForgeDown
    async def main_sha(self) -> str: ...
    async def ci_state(self, sha: str) -> CiState: ...  # the newest ci.yml run on sha that wasn't cancelled
    async def gate_state(self, sha: str) -> GateState: ...  # the "Approval gate" commit status on sha
    async def issue_comments(self, pr: int) -> list[dict]: ...
    async def post_comment(self, pr: int, body: str) -> None: ...
    async def add_label(self, pr: int, label: str) -> None: ...
    async def merge(self, pr: int, head_sha: str) -> bool: ...  # False: refused (head moved, not mergeable)
    async def dispatch_fixer(self) -> None: ...  # office-conflicts.yml
    async def dispatch_gate(self) -> None: ...  # approval-gate.yml
    async def office_paused(self) -> bool | None: ...


class Git(Protocol):
    async def catch_up(self, branch: str, head_sha: str) -> CatchUp: ...  # raises ForgeDown on a network error
    async def approval(self, comments: list[dict], head_sha: str) -> Approval: ...


@dataclass(frozen=True)
class Skip:
    head: str  # the head it was skipped at; a new head always brings it back
    retry: Retry = ""


@dataclass(frozen=True)
class QueueState:
    """What is in flight, kept between ticks in data/merge_queue.json."""

    phase: Phase = "idle"
    pr: int = 0
    head: str = ""  # the head the queue expects; anything else means someone pushed, and it starts over
    main: str = ""  # the main commit that head was brought up to
    since: datetime | None = None  # when this phase started, for the CI and gate waits
    nudged: bool = False  # the approval was carried or the gate started, for this head
    skipped: Mapping[int, Skip] = field(default_factory=dict)
    fixer_owed: bool = False  # a clash was labelled but starting the fixer failed: the next tick starts it


@dataclass(frozen=True)
class Outcome:
    state: QueueState
    line: str
    again: bool  # something changed that lets the same tick do more at once


IDLE: Final = QueueState()
_SHA: Final = re.compile(r"[0-9a-f]{40}")
GATE_CONTEXT: Final = "Approval gate"
