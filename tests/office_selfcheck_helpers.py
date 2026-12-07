"""Fakes and builders for the office self-check tests (#1246): fake Gitea, fake ntfy, fake clock. No network.

The tests are split by check (`test_office_selfcheck*.py`); the fixtures `world` and `pc` live here and each test
file imports the ones it uses.
"""

import json
import os
import sqlite3
from contextlib import closing
from datetime import datetime, timedelta, timezone

import pytest

from arvex.watch.office_checks import Problem
from arvex.watch.self_checks import TIMERS, PrCi, SelfSnapshot
from scripts.office_alarm import self_check

NOW = datetime(2026, 11, 5, 3, 0, tzinfo=timezone.utc)
SHA = "a" * 40


def iso(when):
    return when.strftime("%Y-%m-%dT%H:%M:%SZ")


class FakeGitea:
    """The office as Gitea's API shows it; flip the fields to make checks trip or clear. Records every call."""

    def __init__(self, clock=lambda: NOW):
        self.clock = clock
        self.workflows = {"ci.yml": "active", "office-ci.yml": "active", "release.yml": "active"}
        self.prs = []  # (number, sha)
        self.approved = set()  # PR numbers labelled ready-to-merge
        self.approved_minutes_ago = 120  # when those PRs last changed
        self.bases = {}  # PR number -> the branch it merges into, when not main
        self.clashing = set()  # PR numbers that clash with main
        self.drafts = set()  # PR numbers that are drafts
        self.extra_labels = []  # more labels on every approved PR
        self.ci_minutes_ago = 120  # when the CI runs finished
        self.ci_runs = {}  # sha -> list of conclusions; None for a run still going
        self.commit_hours_ago = 10
        self.timer_minutes_ago = 5
        self.timer_conclusion = "success"
        self.release_hours_ago = 2
        self.tag = "v0.0.12"  # the newest release; before 0.0.15, so a clean nightly alone makes it due (#2298)
        self.ahead = 3  # main's commits since the tag
        self.nightly = [("success", 30)]  # (conclusion, hours ago) of each nightly ci.yml run, newest first
        self.timeline = {}  # PR number -> its timeline entries (#1476)
        self.broken = {}  # path -> GiteaError
        self.calls = []

    async def call(self, method, path, params=None, body=None):
        self.calls.append((method, path, params))
        if path in self.broken:
            raise self.broken[path]
        now = self.clock()
        if path == "/actions/workflows":
            return {"workflows": [{"id": k, "state": v} for k, v in self.workflows.items()]}
        if path == "/pulls":
            page = params["page"]
            return [{"number": n, "head": {"sha": s}, "base": {"ref": self.bases.get(n, "main")},
                     "mergeable": n not in self.clashing,
                     "created_at": iso(now - timedelta(days=9)),
                     "updated_at": iso(now - timedelta(minutes=self.approved_minutes_ago)),
                     "draft": n in self.drafts,
                     "labels": ([{"name": x} for x in ["ready-to-merge", *self.extra_labels]]
                                if n in self.approved else [])}
                    for n, s in self.prs[(page - 1) * 50:page * 50]]
        if path == "/actions/workflows/ci.yml/runs" and (params or {}).get("event") == "schedule":
            return {"workflow_runs": [{"event": "schedule", "status": "completed", "conclusion": c, "head_sha": SHA,
                                       "updated_at": iso(now - timedelta(hours=h))} for c, h in self.nightly]}
        if path == f"/compare/{self.tag}...main":
            return {"total_commits": self.ahead, "commits": []}
        if path == "/actions/workflows/ci.yml/runs":
            finished = iso(now - timedelta(minutes=self.ci_minutes_ago))
            return {"workflow_runs": [c if isinstance(c, dict) else {"conclusion": c, "completed_at": finished}
                                      for c in self.ci_runs.get(params["head_sha"], [])]}
        if path.startswith("/issues/") and path.endswith("/timeline"):
            return self.timeline.get(int(path.split("/")[2]), [])
        if path.startswith("/git/commits/"):
            return {"commit": {"committer": {"date": iso(now - timedelta(hours=self.commit_hours_ago))}}}
        if path.startswith("/actions/workflows/"):
            when = now - timedelta(minutes=self.timer_minutes_ago)
            return {"workflow_runs": [{"conclusion": self.timer_conclusion, "created_at": iso(when)}]}
        if path == "/releases":
            when = now - timedelta(hours=self.release_hours_ago)
            return [{"tag_name": self.tag, "draft": False, "prerelease": False, "published_at": iso(when)}]
        raise AssertionError(path)


class FakeNtfy:
    configured = True

    def __init__(self):
        self.ok = True
        self.sent = []

    async def send(self, text, urgency):
        self.sent.append((text, urgency))
        return self.ok


class World:
    def __init__(self, tmp_path):
        self.now = NOW
        self.gitea = FakeGitea(lambda: self.now)
        self.ntfy = FakeNtfy()
        self.state_path = tmp_path / "office_selfcheck.json"
        self.alerts_path = tmp_path / "office_alerts.json"

    async def run(self, hours=0.0, **kw):
        self.now += timedelta(hours=hours)
        return await self_check(state_path=self.state_path, now=self.now, gitea=self.gitea, channel=self.ntfy,
                                alerts_path=self.alerts_path, **kw)

    def saved(self):
        return json.loads(self.state_path.read_text())

    def pushes(self):
        return [text for text, _ in self.ntfy.sent]


@pytest.fixture
def world(tmp_path):
    return World(tmp_path)


def snapshot(**kw):
    base = dict(workflows={"ci.yml": "active"}, prs=(), last_run={n: NOW for n in TIMERS}, release_at=NOW,
                release_due=False)
    return SelfSnapshot(**{**base, **kw})


def problems(results):
    return sorted(cid for cid, r in results.items() if isinstance(r, Problem))


def ago(minutes):
    return NOW - timedelta(minutes=minutes)


def approved(minutes=120):
    return PrCi(1286, True, merge_ready_at=ago(minutes))


# CI as Gitea shows it: a run that hasn't finished has no conclusion, and says 1970 for when it completed.
UNFINISHED = "1970-01-01T00:00:00Z"
QUEUED = {"id": 9, "status": "queued", "conclusion": None, "completed_at": UNFINISHED}
RUNNING = {"id": 9, "status": "running", "conclusion": None, "completed_at": UNFINISHED}
RED = {"id": 9, "status": "completed", "conclusion": "failure", "completed_at": iso(NOW - timedelta(minutes=120))}
GREEN = {"id": 9, "status": "completed", "conclusion": "success", "completed_at": iso(NOW - timedelta(minutes=120))}
OLD_RED = {**RED, "id": 3}
OLD_GREEN = {**GREEN, "id": 3}


def make_db(path, rows, table="action_runner"):
    with closing(sqlite3.connect(path)) as db:
        db.execute(f"CREATE TABLE {table} (id INTEGER, name TEXT, last_online INTEGER, is_disabled INTEGER, "
                   "deleted INTEGER)")
        db.executemany(f"INSERT INTO {table} VALUES (?, ?, ?, ?, ?)", rows)
        db.commit()
    return path


class PcWorld(World):
    """A self-check with the helper's log and heartbeat as real files."""

    def __init__(self, tmp_path):
        super().__init__(tmp_path)
        self.helper_log = tmp_path / "auto-merge2.log"
        self.helper_log.write_text("log")
        self.beat = tmp_path / "live_plan.json"
        self.beat.write_text("{}")
        self.beating = True  # the helper's loop is going round, so the heartbeat is fresh at each run
        self.log_written(0)

    def log_written(self, minutes_ago):
        when = (self.now - timedelta(minutes=minutes_ago)).timestamp()
        os.utime(self.helper_log, (when, when))

    def beat_stopped(self, minutes_ago):
        self.beating = False
        when = (self.now - timedelta(minutes=minutes_ago)).timestamp()
        os.utime(self.beat, (when, when))

    async def run(self, hours=0.0, **kw):
        if self.beating:
            when = (self.now + timedelta(hours=hours)).timestamp()
            os.utime(self.beat, (when, when))
        return await super().run(hours, helper_log=self.helper_log, helper_beat=self.beat, **kw)


@pytest.fixture
def pc(tmp_path):
    return PcWorld(tmp_path)
