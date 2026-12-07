"""The merge queue (#1476): a fake Gitea and git world, a fake clock, and a real git repo in tmp_path. No network."""

import hashlib
import json
import os
import shutil
import subprocess
from dataclasses import dataclass, field, replace
from datetime import datetime, timedelta, timezone

import pytest

from arvex.watch.gitea import GiteaError
from arvex.watch.merge_queue import (
    CI_STUCK,
    CI_WAIT,
    CLASH,
    GATE_WAIT,
    IDLE,
    READY,
    Approval,
    CatchUp,
    ForgeDown,
    QueuedPr,
    QueueState,
    Skip,
    parse_ci,
    parse_gate,
    parse_pr,
    pick,
    state_from_json,
    state_to_json,
    step,
)
from scripts.merge_queue import (
    BEAT_FILE,
    LOCK_FILE,
    LOG_FILE,
    STATE_FILE,
    GiteaForge,
    LocalGit,
    _settings,
    acquire,
    release,
    tick,
)

NOW = datetime(2026, 11, 11, 3, 0, tzinfo=timezone.utc)


def sha(name: str) -> str:
    return hashlib.sha1(name.encode()).hexdigest()


@dataclass
class Pr:
    number: int
    head: str
    based_on: str  # the main commit its head contains
    labels: set = field(default_factory=lambda: {READY})
    created: datetime = NOW  # the newest unless a test says otherwise
    base: str = "main"
    conflict: bool = False  # git can't merge main into it alone
    files: tuple = ("arvex/brain.py",)


class World:
    """Gitea and git as the queue sees them. Both protocols, so one object keeps them in step."""

    def __init__(self):
        self.main = sha("main-0")
        self.prs: dict[int, Pr] = {}
        self.ci: dict[str, str] = {}  # head -> CI state
        self.gate: dict[str, str] = {}  # head -> Approval gate state
        self.new_ci = "queued"  # what CI on a freshly pushed head starts as
        self.approval_kind = "carry"
        self.paused: bool | None = False
        self.down = False
        self.carried: set[str] = set()
        self.merged: list[tuple[int, str, bool]] = []  # (pr, head, up to date with main when merged)
        self.labelled: list[tuple[int, str]] = []
        self.posted: list[int] = []
        self.dispatched: list[str] = []
        self.pushes: list[str] = []
        self.before_merge = None  # a hook: something happens between the gate and the merge call

    def add(self, number, **kw):
        head = sha(f"pr-{number}")
        self.prs[number] = Pr(number, head, sha("main-old"), **kw)
        self.ci[head] = "green"
        self.gate[head] = "success"
        return self.prs[number]

    def _up(self):
        if self.down:
            raise ForgeDown("GET /pulls failed (unreachable)")

    # Forge
    async def open_prs(self):
        self._up()
        return [QueuedPr(p.number, p.head, f"office/issue-{p.number}", p.base, frozenset(p.labels), p.created)
                for p in self.prs.values()]

    async def main_sha(self):
        self._up()
        return self.main

    async def ci_state(self, head):
        self._up()
        return self.ci.get(head, "none")

    async def gate_state(self, head):
        self._up()
        return self.gate.get(head, "none")

    async def issue_comments(self, pr):
        self._up()
        return []

    async def post_comment(self, pr, body):
        self._up()
        self.posted.append(pr)
        self.carried.add(self.prs[pr].head)

    async def add_label(self, pr, label):
        self._up()
        self.labelled.append((pr, label))
        self.prs[pr].labels.add(label)

    async def merge(self, pr, head):
        self._up()
        if self.before_merge:
            self.before_merge()
        p = self.prs.get(pr)
        if p is None or p.head != head:
            return False
        assert READY in p.labels  # the queue read the labels again; this is the fake's own guard
        self.merged.append((pr, head, p.based_on == self.main))
        self.main = sha(f"main-after-{pr}")
        del self.prs[pr]
        return True

    async def dispatch_fixer(self):
        self._up()
        self.dispatched.append("office-conflicts.yml")

    async def dispatch_gate(self):
        self._up()
        self.dispatched.append("approval-gate.yml")
        for head in self.carried:
            self.gate[head] = "success"

    async def office_paused(self):
        return self.paused

    # Git
    async def catch_up(self, branch, head):
        self._up()
        p = next(p for p in self.prs.values() if f"office/issue-{p.number}" == branch)
        if p.head != head:
            return CatchUp("moved", head, self.main)
        if p.based_on == self.main:
            return CatchUp("current", head, self.main)
        if p.conflict:
            return CatchUp("conflict", head, self.main)
        p.head, p.based_on = sha(f"pr-{p.number}-{len(self.pushes)}"), self.main
        self.pushes.append(f"git push origin HEAD:refs/heads/{branch}")
        self.ci[p.head] = self.new_ci
        self.gate[p.head] = "pending"
        return CatchUp("pushed", p.head, self.main)

    async def approval(self, comments, head):
        if self.approval_kind == "no":
            return Approval("no", "the PR's own change differs from the approved one")
        return Approval(self.approval_kind, comment="### approver\n..." if self.approval_kind == "carry" else "")

    # The outside world moving on between ticks
    def finish_ci(self, result="green"):
        for head, state in self.ci.items():
            if state in ("queued", "running"):
                self.ci[head] = result


async def run(world, state=IDLE, now=NOW, dry_run=False):
    """One tick's worth of steps."""
    lines = []
    for _ in range(30):
        out = await step(state, world, world, now, dry_run)
        lines.append(out.line)
        state = out.state
        if not out.again:
            break
    return state, lines


# -- pick

def queued(number, labels=(READY,), created=NOW, base="main", head=None, branch=None, draft=False):
    return QueuedPr(number, head or sha(str(number)), branch or f"office/issue-{number}", base, frozenset(labels),
                    created, draft)


def test_pick_takes_the_highest_priority_then_the_oldest():
    old, new = NOW - timedelta(days=2), NOW
    prs = [queued(1, created=old), queued(2, (READY, "priority: high"), created=new),
           queued(3, (READY, "priority: high"), created=old - timedelta(days=1)),
           queued(4, (READY, "priority: medium"))]
    assert pick(prs, {}).number == 3
    assert pick([p for p in prs if p.number != 3], {}).number == 2
    assert pick([prs[0], prs[3]], {}).number == 4


@pytest.mark.parametrize("pr", [
    queued(1, labels=()),  # not approved
    queued(1, labels=(READY, CLASH)),
    queued(1, base="release/x"),  # stacked on another branch
    queued(1, draft=True),
    queued(1, branch="-c core.sshCommand=evil"),  # would reach git as an option
    queued(1, branch="office/../x"),
])
def test_pick_leaves_out_what_the_queue_may_not_merge(pr):
    assert pick([pr], {}) is None


def test_a_skipped_pr_waits_for_a_new_head():
    pr = queued(1)
    assert pick([pr], {1: Skip(pr.head_sha)}) is None
    assert pick([pr], {1: Skip(pr.head_sha, "ci")}) is None  # a retry is _back's call, not pick's
    assert pick([replace(pr, head_sha=sha("new"))], {1: Skip(pr.head_sha)}).number == 1


# -- the queue end to end, against the fake world

async def test_three_approved_prs_on_the_same_file_merge_one_at_a_time_each_up_to_date():
    w = World()
    for n in (11, 12, 13):
        w.add(n, created=NOW - timedelta(hours=n))  # 13 is the oldest
    state, ticks = IDLE, 0
    while w.prs and ticks < 20:
        state, _ = await run(w, state, NOW + timedelta(minutes=5 * ticks))
        w.finish_ci()
        ticks += 1
    assert [m[0] for m in w.merged] == [13, 12, 11]
    assert all(up_to_date for _, _, up_to_date in w.merged)
    assert len(w.pushes) == 3 and not any("--force" in p or "+" in p for p in w.pushes)


async def test_a_green_pr_merges_and_the_same_tick_starts_the_next():
    w = World()
    w.add(1, created=NOW - timedelta(hours=2)).based_on = w.main
    w.add(2)
    state, lines = await run(w)
    assert [m[0] for m in w.merged] == [1] and state.pr == 2 and state.phase == "waiting_ci"
    assert any("pr=1 merged" in line for line in lines)


@pytest.mark.parametrize("ci", ["queued", "running"])
async def test_a_pr_whose_ci_is_not_done_is_not_merged_and_the_queue_waits(ci):
    w = World()
    w.new_ci = ci
    w.add(1)
    state, lines = await run(w)
    state, lines = await run(w, state, NOW + timedelta(minutes=5))
    assert w.merged == [] and state.phase == "waiting_ci" and lines[-1] == f"pr=1 state=waiting_ci ci={ci}"


async def test_a_red_pr_is_skipped_with_the_reason_and_the_next_one_merges():
    w = World()
    w.add(1, created=NOW - timedelta(hours=3))
    w.add(2).based_on = w.main
    state, _ = await run(w)
    w.finish_ci("red")
    state, lines = await run(w, state, NOW + timedelta(minutes=5))
    assert any(line.startswith("pr=1 skipped: ci.yml is red") for line in lines)
    assert [m[0] for m in w.merged] == [2] and 1 in state.skipped


async def test_no_ci_run_after_twenty_minutes_skips_the_pr_and_says_why():
    w = World()
    w.new_ci = "none"
    w.add(1)
    state, _ = await run(w)
    state, lines = await run(w, state, NOW + CI_WAIT - timedelta(seconds=1))
    assert state.phase == "waiting_ci" and lines[-1] == "pr=1 state=waiting_ci ci=none"
    state, lines = await run(w, state, NOW + CI_WAIT)
    assert any("pr=1 skipped: no ci.yml run" in line and "after 20 min" in line for line in lines)
    assert w.merged == []


async def test_a_clash_gets_the_label_one_fixer_run_and_the_next_pr_still_merges():
    w = World()
    w.add(1, created=NOW - timedelta(hours=3), conflict=True)
    w.add(2).based_on = w.main
    state, lines = await run(w)
    assert w.labelled == [(1, CLASH)] and w.dispatched.count("office-conflicts.yml") == 1
    assert [m[0] for m in w.merged] == [2]
    await run(w, state, NOW + timedelta(minutes=5))  # still labelled: never picked again, never dispatched again
    assert w.dispatched.count("office-conflicts.yml") == 1


async def test_ready_to_merge_taken_off_before_the_merge_means_no_merge():
    w = World()
    pr = w.add(1)
    pr.based_on = w.main
    w.gate[pr.head] = "pending"  # the queue stops at the gate
    state, _ = await run(w)
    assert state.phase == "waiting_gate"
    pr.labels.discard(READY)
    w.gate[pr.head] = "success"
    state, lines = await run(w, state, NOW + timedelta(minutes=5))
    assert w.merged == [] and state.phase == "idle" and "no longer ready" in lines[0]


async def test_a_carried_approval_is_posted_and_the_gate_must_pass_before_the_merge():
    w = World()
    w.add(1)
    state, _ = await run(w)
    w.finish_ci()
    state, lines = await run(w, state, NOW + timedelta(minutes=5))
    assert w.posted == [1] and "approval-gate.yml" in w.dispatched
    assert any("approval carried, gate started" in line for line in lines)
    state, _ = await run(w, state, NOW + timedelta(minutes=10))
    assert [m[0] for m in w.merged] == [1]


@pytest.mark.parametrize("gate", ["pending", "failure"])
async def test_no_merge_while_the_gate_is_pending_or_failed(gate):
    w = World()
    pr = w.add(1)
    pr.based_on = w.main
    w.gate[pr.head] = gate
    w.approval_kind = "held"  # the approval names this head; the gate just hasn't said so
    w.dispatch_gate = _noop
    state, lines = await run(w)
    later, more = await run(w, state, NOW + GATE_WAIT)
    assert w.merged == []
    if gate == "failure":
        assert any("skipped: the Approval gate failed" in line for line in lines)
    else:
        assert any("skipped: the Approval gate is still pending after 15 min" in line for line in more)


async def _noop():
    return None


async def test_a_catch_up_whose_own_change_differs_is_not_carried_and_not_merged():
    w = World()
    w.approval_kind = "no"
    w.add(1)
    state, _ = await run(w)
    w.finish_ci()
    state, lines = await run(w, state, NOW + timedelta(minutes=5))
    assert w.posted == [] and w.merged == [] and "approval-gate.yml" not in w.dispatched
    assert any("skipped: not carryable: the PR's own change differs" in line for line in lines)


async def test_main_moving_before_the_merge_catches_the_pr_up_again():
    w = World()
    pr = w.add(1)
    pr.based_on = w.main
    w.gate[pr.head] = "pending"
    w.approval_kind = "held"
    w.dispatch_gate = _noop
    state, _ = await run(w)
    w.main = sha("someone-pushed-to-main")
    w.gate[pr.head] = "success"
    state, lines = await run(w, state, NOW + timedelta(minutes=5))
    assert w.merged == [] and any("main moved" in line for line in lines) and len(w.pushes) == 1


async def test_a_head_pushed_by_someone_else_is_started_again():
    w = World()
    w.add(1)
    state, _ = await run(w)
    w.prs[1].head = sha("developer-push")
    state, lines = await run(w, state, NOW + timedelta(minutes=5))
    assert "dropped: its head moved" in lines[0] and w.merged == []


@pytest.mark.parametrize("paused", [True, None])
async def test_nothing_happens_while_the_office_is_paused_or_that_is_unknown(paused):
    w = World()
    w.add(1).based_on = w.main
    w.paused = paused
    state, lines = await run(w)
    assert w.merged == [] and w.pushes == [] and state == IDLE and "nothing merges" in lines[0]


async def test_gitea_down_raises_and_merges_nothing():
    w = World()
    w.add(1).based_on = w.main
    w.down = True
    with pytest.raises(ForgeDown):
        await step(IDLE, w, w, NOW)
    assert w.merged == []


async def test_a_dry_run_stops_before_any_write():
    w = World()
    w.add(1)
    state, lines = await run(w, dry_run=True)
    assert w.pushes == [] and state == IDLE and "dry run: would catch it up" in lines[-1]
    w.add(2).based_on = w.main
    w.prs[2].created = NOW - timedelta(days=5)
    w.gate[w.prs[2].head] = "pending"
    state = QueueState("waiting_gate", 2, w.prs[2].head, w.main, NOW)
    _, lines = await run(w, state, dry_run=True)
    assert w.posted == [] and w.dispatched == [] and "dry run: would post the carried approval" in lines[-1]
    w.gate[w.prs[2].head] = "success"
    _, lines = await run(w, state, dry_run=True)
    assert w.merged == [] and "dry run: would merge" in lines[-1]


async def test_a_refused_merge_skips_the_pr_so_the_queue_moves_on():
    w = World()
    w.add(1, created=NOW - timedelta(hours=3)).based_on = w.main
    w.add(2).based_on = w.main

    async def refuse(pr, head):
        return False if pr == 1 else await World.merge(w, pr, head)
    w.merge = refuse
    state, lines = await run(w)
    assert any("pr=1 skipped: Gitea refused the merge" in line for line in lines)
    assert [m[0] for m in w.merged] == [2]


async def test_red_then_re_run_green_on_the_same_head_comes_back_and_merges():
    w = World()
    w.add(1)
    state, _ = await run(w)
    head = w.prs[1].head
    w.finish_ci("red")
    state, _ = await run(w, state, NOW + timedelta(minutes=5))
    state, lines = await run(w, state, NOW + timedelta(minutes=10))
    assert lines == ["queue empty"] and state.skipped[1] == Skip(head, "ci")  # still red: stays out
    w.ci[head] = "green"  # someone re-ran ci.yml; nothing was pushed
    state, lines = await run(w, state, NOW + timedelta(minutes=15))
    assert lines[0] == "pr=1 back in the queue: what skipped it is green now" and 1 not in state.skipped
    state, _ = await run(w, state, NOW + timedelta(minutes=20))
    assert w.merged == [(1, head, True)] and len(w.pushes) == 1


async def test_a_gate_that_goes_green_after_the_wait_comes_back_and_merges():
    w = World()
    pr = w.add(1)
    pr.based_on = w.main
    w.gate[pr.head] = "pending"
    w.approval_kind = "held"
    w.dispatch_gate = _noop
    state, _ = await run(w)
    state, lines = await run(w, state, NOW + GATE_WAIT)
    assert any("skipped: the Approval gate is still pending" in line for line in lines)
    state, lines = await run(w, state, NOW + GATE_WAIT + timedelta(minutes=5))
    assert lines == ["queue empty"]
    w.gate[pr.head] = "success"  # the gate's run got through the backlog
    state, _ = await run(w, state, NOW + GATE_WAIT + timedelta(minutes=10))
    assert w.merged == [(1, pr.head, True)]


@pytest.mark.parametrize("ci", ["queued", "running"])
async def test_a_ci_run_stuck_for_two_hours_is_skipped_and_the_next_pr_merges(ci):
    w = World()
    w.new_ci = ci
    w.add(1, created=NOW - timedelta(hours=3))
    w.add(2).based_on = w.main
    state, _ = await run(w)
    state, lines = await run(w, state, NOW + CI_STUCK - timedelta(seconds=1))
    assert state.pr == 1 and lines[-1] == f"pr=1 state=waiting_ci ci={ci}"
    state, lines = await run(w, state, NOW + CI_STUCK)
    assert any(line.startswith(f"pr=1 skipped: ci.yml still {ci}") and "after 2 h" in line for line in lines)
    state, _ = await run(w, state, NOW + CI_STUCK + timedelta(minutes=5))
    assert [m[0] for m in w.merged] == [2] and state.skipped[1].retry == "ci"


async def test_a_fixer_dispatch_that_fails_after_the_label_is_started_next_tick():
    w = World()
    w.add(1, conflict=True)
    tries = []

    async def down_once():
        tries.append(1)
        if len(tries) == 1:
            raise ForgeDown("POST /actions/workflows/office-conflicts.yml/dispatches failed (502)")
    w.dispatch_fixer = down_once
    state, lines = await run(w)
    assert w.labelled == [(1, CLASH)] and state.fixer_owed and "conflict fixer not started" in lines[-1]
    state, lines = await run(w, state, NOW + timedelta(minutes=5))
    assert lines[0] == "conflict fixer started (owed from an earlier tick)" and not state.fixer_owed
    await run(w, state, NOW + timedelta(minutes=10))
    assert len(tries) == 2 and w.labelled == [(1, CLASH)]


# -- reading Gitea's answers

def test_parse_ci_reads_the_newest_run_that_was_not_cancelled():
    assert parse_ci({"workflow_runs": []}) == "none"
    runs = [{"id": 1, "status": "completed", "conclusion": "failure"},
            {"id": 2, "status": "completed", "conclusion": "success"},
            {"id": 3, "status": "completed", "conclusion": "cancelled"}]
    assert parse_ci({"workflow_runs": runs}) == "green"
    assert parse_ci({"workflow_runs": runs[:1]}) == "red"
    assert parse_ci({"workflow_runs": [{"id": 4, "status": "running", "conclusion": ""}]}) == "running"
    assert parse_ci({"workflow_runs": [{"id": 4, "status": "waiting", "conclusion": ""}]}) == "queued"
    with pytest.raises(ForgeDown):
        parse_ci(["odd"])


def test_parse_gate_reads_the_approval_gate_status_only():
    assert parse_gate({"statuses": [{"id": 1, "context": "CI / test", "status": "success"}]}) == "none"
    both = [{"id": 1, "context": "Approval gate", "status": "pending"},
            {"id": 2, "context": "Approval gate", "status": "success"}]
    assert parse_gate({"statuses": both}) == "success"
    assert parse_gate({"statuses": [{"id": 1, "context": "Approval gate", "status": "error"}]}) == "failure"
    with pytest.raises(ForgeDown):
        parse_gate(None)


def test_parse_pr_leaves_out_forks_and_odd_answers():
    item = {"number": 5, "head": {"sha": sha("h"), "ref": "office/issue-5", "repo_id": 1},
            "base": {"ref": "main", "repo_id": 1}, "labels": [{"name": READY}], "created_at": "2026-11-10T00:00:00Z"}
    pr = parse_pr(item)
    assert pr is not None and pr.number == 5 and READY in pr.labels and not pr.draft
    assert parse_pr({**item, "head": {**item["head"], "repo_id": 2}}) is None
    assert parse_pr({**item, "number": True}) is None
    assert parse_pr({**item, "created_at": "yesterday"}) is None


def test_the_state_survives_a_round_trip_and_a_broken_file_is_idle():
    state = QueueState("waiting_gate", 7, sha("h"), sha("m"), NOW, True, {3: Skip(sha("x")), 4: Skip(sha("y"), "ci")},
                       True)
    assert state_from_json(json.loads(json.dumps(state_to_json(state)))) == state
    odd = {**state_to_json(state), "skipped": {"3": {"head": sha("x"), "retry": "soon"}, "4": "not a skip"}}
    assert state_from_json(odd).skipped == {}  # an odd entry is dropped: the PR is only picked again, which is safe
    assert state_from_json({"v": 1, "phase": "waiting_ci", "pr": 7, "head": "nope"}) == IDLE
    assert state_from_json("garbage") == IDLE
    assert state_from_json({**state_to_json(state), "since": None}).phase == "idle"


# -- the script: lock, heartbeat, log, kill switch, dry run

def test_two_copies_cannot_both_hold_the_lock(tmp_path):
    lock = tmp_path / LOCK_FILE
    assert acquire(lock, NOW) is True
    assert acquire(lock, NOW + timedelta(minutes=5)) is False
    release(lock)
    assert acquire(lock, NOW) is True


def test_a_lock_left_by_a_dead_run_counts_after_thirty_minutes(tmp_path):
    lock = tmp_path / LOCK_FILE
    assert acquire(lock, NOW)
    assert not acquire(lock, NOW + timedelta(minutes=29))
    assert acquire(lock, NOW + timedelta(minutes=30))


async def test_a_tick_with_the_lock_held_merges_nothing(tmp_path):
    w = World()
    w.add(1).based_on = w.main
    acquire(tmp_path / LOCK_FILE, NOW)
    line = await tick(data=tmp_path, forge=w, git=w, now=lambda: NOW)
    assert "another run holds the lock" in line and w.merged == []
    assert (tmp_path / BEAT_FILE).is_file() and "another run" in (tmp_path / LOG_FILE).read_text(encoding="utf-8")


async def test_a_tick_merges_writes_one_log_line_and_frees_the_lock(tmp_path):
    w = World()
    w.add(1).based_on = w.main
    line = await tick(data=tmp_path, forge=w, git=w, now=lambda: NOW)
    assert [m[0] for m in w.merged] == [1] and "pr=1 merged" in line
    assert len((tmp_path / LOG_FILE).read_text(encoding="utf-8").splitlines()) == 1
    assert not (tmp_path / LOCK_FILE).exists()
    assert json.loads((tmp_path / BEAT_FILE).read_text(encoding="utf-8"))["at"].startswith("2026-11-11T03:00")


async def test_the_kill_switch_does_nothing_but_still_beats(tmp_path):
    w = World()
    w.add(1).based_on = w.main
    line = await tick(data=tmp_path, forge=w, git=w, now=lambda: NOW, switch=" OFF ")
    assert "ARVEX_MERGE_QUEUE=off" in line and w.merged == [] and (tmp_path / BEAT_FILE).is_file()


async def test_gitea_down_ends_the_tick_with_the_state_kept_and_the_next_tick_carries_on(tmp_path):
    w = World()
    w.add(1)
    await tick(data=tmp_path, forge=w, git=w, now=lambda: NOW)  # caught up, waiting for CI
    saved = (tmp_path / STATE_FILE).read_text(encoding="utf-8")
    w.finish_ci()
    w.down = True
    line = await tick(data=tmp_path, forge=w, git=w, now=lambda: NOW + timedelta(minutes=5))
    assert "can't be used" in line and "state kept" in line and w.merged == []
    assert (tmp_path / STATE_FILE).read_text(encoding="utf-8") == saved and not (tmp_path / LOCK_FILE).exists()
    w.down = False
    await tick(data=tmp_path, forge=w, git=w, now=lambda: NOW + timedelta(minutes=10))
    await tick(data=tmp_path, forge=w, git=w, now=lambda: NOW + timedelta(minutes=15))
    assert [m[0] for m in w.merged] == [1]


async def test_a_dry_run_tick_writes_nothing(tmp_path):
    w = World()
    w.add(1).based_on = w.main
    line = await tick(data=tmp_path, forge=w, git=w, now=lambda: NOW, dry_run=True)
    assert "dry run: would catch it up" in line and w.merged == [] and w.pushes == []
    assert list(tmp_path.iterdir()) == []  # no state, lock, heartbeat or log


# -- the Gitea adapter

class FakeClient:
    def __init__(self, fail=None):
        self.fail = fail or {}  # (method, path) -> status
        self.calls = []

    async def call(self, method, path, params=None, body=None):
        self.calls.append((method, path, body))
        if (method, path) in self.fail:
            raise GiteaError(self.fail[(method, path)])
        if path == "/pulls/3":
            return {"body": "Closes #1476 and fixes #12."}
        return {}


@pytest.mark.parametrize("status, merged", [(405, False), (409, False)])
async def test_a_merge_gitea_refuses_is_false(status, merged):
    forge = GiteaForge(FakeClient({("POST", "/pulls/3/merge"): status}))
    assert await forge.merge(3, sha("h")) is merged


async def test_a_merge_sends_the_head_it_checked_and_closes_what_the_pr_closes():
    client = FakeClient()
    assert await GiteaForge(client).merge(3, sha("h")) is True
    body = client.calls[-1][2]
    assert body["head_commit_id"] == sha("h") and body["Do"] == "squash"
    assert "Closes #1476" in body["merge_message_field"] and "fixes #12" in body["merge_message_field"]


@pytest.mark.parametrize("status", [None, 500])
async def test_a_merge_call_that_fails_otherwise_is_forge_down(status):
    with pytest.raises(ForgeDown):
        await GiteaForge(FakeClient({("POST", "/pulls/3/merge"): status})).merge(3, sha("h"))


async def test_an_unreadable_pause_counts_as_paused():
    assert await GiteaForge(FakeClient({("GET", "/issues"): None})).office_paused() is None


# -- git, for real, in a temporary repo

def _git(cwd, *args):
    return subprocess.run(["git", *args], cwd=cwd, capture_output=True, text=True, check=True).stdout.strip()


@pytest.fixture
def repos(tmp_path, monkeypatch):
    if shutil.which("git") is None:
        pytest.skip("git isn't installed")
    for key, value in {"GIT_AUTHOR_NAME": "t", "GIT_AUTHOR_EMAIL": "t@example.com", "GIT_COMMITTER_NAME": "t",
                       "GIT_COMMITTER_EMAIL": "t@example.com", "GIT_CONFIG_NOSYSTEM": "1",
                       "GIT_CONFIG_GLOBAL": os.devnull}.items():
        monkeypatch.setenv(key, value)
    origin, dev, queue = tmp_path / "origin.git", tmp_path / "dev", tmp_path / "queue"
    _git(tmp_path, "init", "--quiet", "--bare", str(origin))
    _git(tmp_path, "init", "--quiet", "-b", "main", str(dev))
    (dev / "a.txt").write_text("one\ntwo\nthree\n", encoding="utf-8")
    _git(dev, "add", ".")
    _git(dev, "commit", "--quiet", "-m", "start")
    _git(dev, "remote", "add", "origin", str(origin))
    _git(dev, "push", "--quiet", "origin", "main")
    _git(dev, "checkout", "--quiet", "-b", "office/issue-1")
    (dev / "b.txt").write_text("feature\n", encoding="utf-8")
    _git(dev, "add", ".")
    _git(dev, "commit", "--quiet", "-m", "feature")
    _git(dev, "push", "--quiet", "origin", "office/issue-1")
    _git(tmp_path, "clone", "--quiet", str(origin), str(queue))
    return dev, queue


def _main_moves(dev, text="one\ntwo\nthree\nfour\n"):
    _git(dev, "checkout", "--quiet", "main")
    (dev / "a.txt").write_text(text, encoding="utf-8")
    _git(dev, "commit", "--quiet", "-am", "main moves")
    _git(dev, "push", "--quiet", "origin", "main")
    _git(dev, "checkout", "--quiet", "office/issue-1")


async def test_real_git_a_branch_already_on_main_is_current(repos):
    dev, queue = repos
    head = _git(dev, "rev-parse", "HEAD")
    assert (await LocalGit(queue).catch_up("office/issue-1", head)).result == "current"


async def test_real_git_catch_up_pushes_a_plain_merge_commit_and_the_approval_carries(repos):
    dev, queue = repos
    approved = _git(dev, "rev-parse", "HEAD")
    _main_moves(dev)
    calls = []
    git = LocalGit(queue)
    real = git._run
    git._run = lambda args: calls.append(args) or real(args)
    done = await git.catch_up("office/issue-1", approved)
    assert done.result == "pushed" and done.head != approved
    pushes = [a for a in calls if a[0] == "push"]
    assert pushes == [["push", "--porcelain", "origin", "HEAD:refs/heads/office/issue-1"]]
    _git(dev, "fetch", "--quiet", "origin")
    assert _git(dev, "rev-parse", "origin/office/issue-1") == done.head
    assert _git(dev, "rev-parse", f"{done.head}^1") == approved and _git(dev, "rev-parse", "origin/main") == done.main
    verdict = {"user": {"login": "github-actions[bot]"}, "created_at": "2026-11-11T00:00:00Z",
               "body": f"### approver\nReviewed: {approved}\n\nVERDICT: APPROVE"}
    carried = await git.approval([verdict], done.head)
    assert carried.kind == "carry" and f"Reviewed: {done.head}" in carried.comment
    assert (await git.approval([verdict], approved)).kind == "held"


async def test_real_git_a_gitea_bot_approval_carries_with_the_gitea_url_left_blank(repos, monkeypatch):
    dev, queue = repos
    for key in ("GITHUB_SERVER_URL", "GITEA_URL"):
        monkeypatch.delenv(key, raising=False)
    for key, value in {"ARVEX_GITEA_URL": "", "ARVEX_MERGE_QUEUE_TOKEN": "t",
                       "ARVEX_MERGE_QUEUE_CLONE": str(queue)}.items():
        monkeypatch.setenv(key, value)
    approved = _git(dev, "rev-parse", "HEAD")
    _main_moves(dev)
    git = LocalGit(queue)
    done = await git.catch_up("office/issue-1", approved)
    verdict = {"user": {"login": "gitea-actions"}, "created_at": "2026-11-11T00:00:00Z",
               "body": f"### approver\nReviewed: {approved}\n\nVERDICT: APPROVE"}
    _settings()  # what _main does before the tick; .env.example ships ARVEX_GITEA_URL blank
    carried = await git.approval([verdict], done.head)
    assert carried.kind == "carry" and f"Reviewed: {done.head}" in carried.comment


async def test_real_git_a_commit_after_the_approval_is_not_carryable(repos):
    dev, queue = repos
    approved = _git(dev, "rev-parse", "HEAD")
    (dev / "b.txt").write_text("feature, changed\n", encoding="utf-8")
    _git(dev, "commit", "--quiet", "-am", "more")
    _git(dev, "push", "--quiet", "origin", "office/issue-1")
    head = _git(dev, "rev-parse", "HEAD")
    _git(queue, "fetch", "--quiet", "origin")
    verdict = {"user": {"login": "github-actions[bot]"},
               "body": f"### approver\nReviewed: {approved}\n\nVERDICT: APPROVE"}
    found = await LocalGit(queue).approval([verdict], head)
    assert found.kind == "no" and "other than merges" in found.reason


async def test_real_git_a_clash_is_a_conflict_and_leaves_the_clone_clean(repos):
    dev, queue = repos
    (dev / "a.txt").write_text("one\nTWO on the branch\nthree\n", encoding="utf-8")
    _git(dev, "commit", "--quiet", "-am", "branch edit")
    _git(dev, "push", "--quiet", "origin", "office/issue-1")
    head = _git(dev, "rev-parse", "HEAD")
    _main_moves(dev, "one\nTWO on main\nthree\n")
    done = await LocalGit(queue).catch_up("office/issue-1", head)
    assert done.result == "conflict" and _git(queue, "status", "--porcelain") == ""
    _git(dev, "fetch", "--quiet", "origin")
    assert _git(dev, "rev-parse", "origin/office/issue-1") == head  # nothing pushed


async def test_real_git_a_head_that_moved_is_not_touched(repos):
    dev, queue = repos
    _main_moves(dev)
    done = await LocalGit(queue).catch_up("office/issue-1", sha("an older head"))
    assert done.result == "moved"


async def test_real_git_an_unreachable_remote_is_forge_down(repos, tmp_path):
    _, queue = repos
    _git(queue, "remote", "set-url", "origin", str(tmp_path / "gone.git"))
    with pytest.raises(ForgeDown):
        await LocalGit(queue).catch_up("office/issue-1", sha("x"))
