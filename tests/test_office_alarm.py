"""The office alarm (#1152): fake Gitea, fake ntfy, fake clock. No network, no sleeping."""

import asyncio
import json
import os
import sqlite3
import subprocess
import sys
from contextlib import closing
from datetime import datetime, timedelta, timezone

import pytest

from arvex.notify import Urgency
from arvex.watch.alarm_checks import AlarmSnapshot, alarm_text, run_alarm_checks
from arvex.watch.gitea import GiteaError
from arvex.watch.office_checks import UNKNOWN, JobFacts, OfficeSnapshot, Problem, RunnerFacts
from arvex.watch.office_read import healthz_with_retry, probe_healthz, read_alarm
from arvex.watch.office_state import decide, decide_recovering, fresh_state
from scripts import office_alarm
from scripts.office_alarm import ALERTS_FILE, run_once

NOW = datetime(2026, 11, 2, 3, 0, tzinfo=timezone.utc)
TOPIC = "sentinel-topic-do-not-print-9f3a"


def iso(when):
    return when.strftime("%Y-%m-%dT%H:%M:%SZ")


def ago(minutes):
    return NOW - timedelta(minutes=minutes)


class FakeGitea:
    """The office as Gitea shows it; flip the fields to make checks trip or clear. Records every call."""

    def __init__(self, clock=lambda: NOW):
        self.clock = clock
        self.last_job_minutes = 5  # newest job started this long ago
        self.job_status = "running"
        self.waiting_minutes: int | None = None  # the job's update time, this long ago (None: Gitea gives none)
        self.queued_tickets = 0
        self.in_review = 0
        self.paused = 0
        self.autopilot: str | GiteaError = "true"
        self.runner_online = True
        self.runner_busy: bool | None = True
        self.office_error: GiteaError | None = None  # set: the four office reads fail (a token that can't read)
        self.queued_error: GiteaError | None = None  # set: only the queued jobs' list fails
        self.queued_answer = None  # set: Gitea's answer for the queued jobs, as recorded
        self.fast: str | GiteaError = GiteaError(404)  # OFFICE_FAST_RUNNER; 404: not set
        self.prs = []  # the open PRs
        self.main_runs: list | GiteaError = [{"id": 1, "head_branch": "main", "event": "push", "conclusion": "success",
                                              "completed_at": iso(NOW - timedelta(hours=1))}]  # ci.yml on main
        self.nightly_runs: list | GiteaError = [{"id": 1, "head_branch": "main", "event": "schedule",
                                                 "conclusion": "success",
                                                 "completed_at": iso(NOW - timedelta(hours=2))}]  # its nightly runs
        self.review_runs: list | GiteaError = []  # office-review-pr.yml's runs
        self.review_jobs = {}  # run id -> its jobs, or a GiteaError
        self.quiet: str | GiteaError = "off"  # OFFICE_QUIET_HOURS
        self.calls = []

    async def call(self, method, path, params=None, body=None):
        self.calls.append((method, path))
        if self.office_error is not None and path in ("/pulls", "/actions/tasks", "/actions/jobs", "/actions/runners"):
            raise self.office_error
        if path == "/pulls":
            return self.prs if params["state"] == "open" else []
        nightly = (params or {}).get("event") == "schedule"
        answers = {"/actions/workflows/ci.yml/runs": self.nightly_runs if nightly else self.main_runs,
                   "/actions/workflows/office-review-pr.yml/runs": self.review_runs,
                   "/actions/variables/OFFICE_QUIET_HOURS": self.quiet,
                   **{f"/actions/runs/{i}/jobs": jobs for i, jobs in self.review_jobs.items()}}
        if path in answers:
            if isinstance(answers[path], GiteaError):
                raise answers[path]
            if path.endswith("/jobs"):
                return {"jobs": answers[path], "total_count": len(answers[path])}
            return {"name": "OFFICE_QUIET_HOURS", "data": self.quiet} if "variables" in path else {
                "workflow_runs": answers[path], "total_count": len(answers[path])}
        started = self.clock() - timedelta(minutes=self.last_job_minutes)
        if path == "/actions/tasks":  # a task is a job a runner took: never a waiting one
            tasks = [] if self.job_status == "waiting" else [
                {"status": self.job_status, "created_at": iso(started), "name": "scope"}]
            return {"workflow_runs": tasks}
        if path == "/actions/jobs":
            assert params["status"] == "queued"
            if self.queued_error is not None:
                raise self.queued_error
            if self.queued_answer is not None:
                return self.queued_answer
            if self.job_status != "waiting":
                return {"jobs": [], "total_count": 0}
            # a wait Gitea can time: a job no runner has taken yet; else a re-run, whose wait began at no known time
            fresh = self.waiting_minutes is not None
            created = self.clock() - timedelta(minutes=self.waiting_minutes) if fresh else started
            return {"jobs": [{"id": 1, "status": "queued", "created_at": iso(created), "name": "scope",
                              "labels": ["ubuntu-latest"], "run_attempt": 0 if fresh else 1}], "total_count": 1}
        if path == "/actions/variables/OFFICE_FAST_RUNNER":
            if isinstance(self.fast, GiteaError):
                raise self.fast
            return {"name": "OFFICE_FAST_RUNNER", "data": self.fast}
        if path == "/actions/runners":
            runner = {"id": 7, "name": "DILSHAN-2", "status": "online" if self.runner_online else "offline"}
            if self.runner_busy is not None:
                runner["busy"] = self.runner_busy
            return {"runners": [runner]}
        if path == "/issues":
            if params["labels"] == "office-paused":
                return [{"labels": [{"name": "office-paused"}]}] * self.paused
            tickets = [{"labels": [{"name": "office-queue"}]}] * self.queued_tickets
            return tickets + [{"labels": [{"name": "office-queue"}, {"name": "in-review"}]}] * self.in_review
        if path == "/actions/variables/OFFICE_AUTOPILOT":
            if isinstance(self.autopilot, GiteaError):
                raise self.autopilot
            return {"name": "OFFICE_AUTOPILOT", "data": self.autopilot}
        raise AssertionError(path)


class FakeNtfy:
    configured = True

    def __init__(self, ok=True):
        self.ok = ok
        self.sent = []

    async def send(self, text, urgency):
        self.sent.append((text, urgency))
        return self.ok


class World:
    """Everything one run needs, with a clock the test moves."""

    def __init__(self, tmp_path):
        self.now = NOW
        self.gitea = FakeGitea(lambda: self.now)
        self.ntfy = FakeNtfy()
        self.up = True
        self.state_path = tmp_path / "office_alarm.json"
        self.alerts_path = tmp_path / ALERTS_FILE
        self.merge_log = None
        self.runner_db = None
        self.probes = 0
        self.sleeps = []

    async def probe(self):
        self.probes += 1
        return self.up

    async def sleep(self, seconds):
        self.sleeps.append(seconds)

    async def run(self, minutes=0, **kw):
        self.now = self.now + timedelta(minutes=minutes)
        return await run_once(state_path=self.state_path, now=self.now, probe=self.probe, channel=self.ntfy,
                              gitea=self.gitea, alerts_path=self.alerts_path, merge_log=self.merge_log,
                              sleep=self.sleep, runner_db=self.runner_db, **kw)

    def runners(self, *rows):
        """Gitea's runner table: (labels, minutes since it last checked in, or None for never)."""
        self.runner_db = self.runner_db or self.state_path.parent / "gitea.db"
        with closing(sqlite3.connect(self.runner_db)) as db:
            db.execute("DROP TABLE IF EXISTS action_runner")
            db.execute("CREATE TABLE action_runner (id INTEGER, name TEXT, agent_labels TEXT, last_online INTEGER, "
                       "is_disabled INTEGER, deleted INTEGER)")
            db.executemany("INSERT INTO action_runner VALUES (?, ?, ?, ?, 0, NULL)", [
                (i, f"runner-{i}", json.dumps(labels),
                 0 if seen is None else int((self.now - timedelta(minutes=seen)).timestamp()))
                for i, (labels, seen) in enumerate(rows, 1)])
            db.commit()

    def alerts(self, mode="all", last_ok_minutes=None):
        state = fresh_state(mode)
        if last_ok_minutes is not None:
            state["last_ok"] = iso(self.now - timedelta(minutes=last_ok_minutes))
        self.alerts_path.write_text(json.dumps(state))

    def saved(self):
        return json.loads(self.state_path.read_text())


@pytest.fixture
def world(tmp_path):
    return World(tmp_path)


async def test_a_healthy_office_pushes_nothing_and_only_reads(world):
    out = await world.run()
    assert world.ntfy.sent == [] and "push: none needed" in out and "unreadable" not in out
    assert {m for m, _ in world.gitea.calls} == {"GET"}
    assert [p for _, p in world.gitea.calls].count("/actions/runners") == 1  # one answer serves both readers
    assert world.saved()["problems"] == {}


async def test_a_token_that_cant_read_the_office_says_so_instead_of_looking_quiet(world):
    world.gitea.office_error = GiteaError(403)
    out = await world.run()
    assert "office: unreadable" in out and "problems: none" in out and world.ntfy.sent == []


async def test_gitea_down_is_pushed_once_and_masks_every_other_check(world):
    world.up = False
    world.gitea.autopilot = "false"  # would trip if the other checks ran
    out = await world.run()
    assert "problems: none" in out and world.ntfy.sent == []  # #1692: told once it has lasted 5 minutes
    out = await world.run(5)
    assert "gitea_down" in out and "autopilot_off" not in out
    [(text, urgency)] = world.ntfy.sent
    assert text == "Gitea has stopped answering." and urgency is Urgency.URGENT
    assert world.sleeps == [20.0, 20.0] and world.probes == 4  # one retry inside each run
    assert world.gitea.calls == []  # nothing else was read while it is down


async def test_one_push_per_problem_per_hour_across_runs_then_again(world):
    world.up = False
    await world.run()
    await world.run(5)  # first told 5 minutes in
    for _ in range(11):  # 10, 15 ... 60 minutes in
        await world.run(5)
    assert len(world.ntfy.sent) == 1
    await world.run(5)  # 60 minutes after the first push
    assert len(world.ntfy.sent) == 2


async def test_back_to_normal_is_pushed_once_when_a_told_problem_clears(world):
    world.up = False
    await world.run()
    await world.run(5)
    world.up = True
    await world.run(5)
    await world.run(5)
    assert [t for t, _ in world.ntfy.sent] == ["Gitea has stopped answering.",
                                              "Back to normal: Gitea is answering again."]
    assert world.ntfy.sent[1][1] is Urgency.NORMAL


async def test_a_flapping_problem_is_still_told_once_an_hour(world):
    world.gitea.autopilot = "false"
    await world.run()
    world.gitea.autopilot = "true"
    await world.run(5)  # back to normal push
    world.gitea.autopilot = "false"
    await world.run(5)  # trips again 10 minutes in: not told again yet
    assert len(world.ntfy.sent) == 2
    await world.run(50)  # an hour after the first push
    assert [t for t, _ in world.ntfy.sent][-1] == "Office autopilot is off."


async def test_a_problem_flapping_inside_the_hour_pushes_twice_in_all(world):
    world.gitea.autopilot = "false"
    await world.run()
    for _ in range(3):  # on, off, on, off, on, off ... every 5 minutes, all inside the hour
        world.gitea.autopilot = "true"
        await world.run(5)
        world.gitea.autopilot = "false"
        await world.run(5)
    world.gitea.autopilot = "true"
    await world.run(5)
    assert [t for t, _ in world.ntfy.sent] == ["Office autopilot is off.",
                                              "Back to normal: office autopilot is on again."]
    assert world.saved()["problems"] == {}


async def test_an_episode_never_told_clears_quietly_even_after_the_cooldown_hour(world):
    world.gitea.autopilot = "false"
    await world.run()
    world.gitea.autopilot = "true"
    await world.run(5)  # back to normal
    world.alerts("off")  # Dilshan turns the alerts off; the alarm tells only Gitea down from now on
    world.gitea.autopilot = "false"
    await world.run(5)
    await world.run(60)  # the cooldown from the first push has expired, but mode off keeps this one untold
    world.gitea.autopilot = "true"
    await world.run(5)
    assert len(world.ntfy.sent) == 2  # no "Back to normal" for a problem that was never told


async def test_a_problem_that_was_never_told_clears_quietly(world):
    world.gitea.runner_online = False
    await world.run()  # offline, not 5 minutes yet
    world.gitea.runner_online = True
    await world.run(2)
    assert world.ntfy.sent == []


async def test_office_paused_and_autopilot_off_are_urgent(world):
    world.gitea.paused = 1
    world.gitea.autopilot = "false"
    await world.run()
    [(text, urgency)] = world.ntfy.sent
    assert text == "The office is paused. Office autopilot is off." and urgency is Urgency.URGENT


async def test_an_autopilot_variable_we_cant_read_is_quiet_not_off(world):
    world.gitea.autopilot = GiteaError(403)
    out = await world.run()
    assert world.ntfy.sent == [] and "autopilot" not in out


async def test_no_job_for_30_minutes_with_tickets_queued_is_a_stopped_office(world):
    world.gitea.queued_tickets = 2
    world.gitea.last_job_minutes = 29
    await world.run()
    assert world.ntfy.sent == []
    world.gitea.last_job_minutes = 41
    await world.run()
    assert world.ntfy.sent[0][0] == "The office has stopped: no job has started for 41 minutes while tickets wait."


async def test_nothing_queued_or_only_in_review_tickets_is_not_a_stopped_office(world):
    world.gitea.last_job_minutes = 600
    await world.run()
    world.gitea.in_review = 3
    await world.run(5)
    assert world.ntfy.sent == []


async def test_a_runner_offline_is_told_after_five_minutes(world):
    world.gitea.runner_online = False
    await world.run()
    await world.run(4)
    assert world.ntfy.sent == []
    await world.run(1)
    assert world.ntfy.sent[0][0] == "A test runner is offline."


async def test_an_idle_runner_while_a_job_waits_is_told(world):
    world.gitea.job_status = "waiting"
    world.gitea.last_job_minutes = 10
    world.gitea.runner_busy = False
    world.alerts(last_ok_minutes=1)  # ARVEX tells the queue and merge checks; this is the alarm's own
    await world.run()
    [(text, urgency)] = world.ntfy.sent
    assert text == "A test runner is idle while jobs wait." and urgency is Urgency.NORMAL


async def test_an_idle_runner_is_not_also_told_as_a_stuck_queue(world):
    world.gitea.job_status = "waiting"
    world.gitea.last_job_minutes = 10
    world.gitea.runner_busy = False  # ARVEX isn't polling: the alarm covers queue_stuck too
    out = await world.run()
    assert "runner_idle" in out and "queue_stuck" not in out
    [(text, _)] = world.ntfy.sent
    assert "A test runner is idle while jobs wait." in text and "queue is stuck" not in text
    world.gitea.runner_busy = True
    world.gitea.job_status = "running"  # the queue moves again
    out = await world.run(5)
    assert "problems: none" in out and "runner_idle" in out and "queue_stuck" not in out


async def test_a_busy_runner_or_a_young_queue_is_not_idle(world):
    world.gitea.job_status = "waiting"
    world.gitea.last_job_minutes = 10
    world.gitea.runner_busy = True
    await world.run()
    world.gitea.runner_busy = False
    world.gitea.last_job_minutes = 3
    await world.run(5)
    world.gitea.last_job_minutes = 10
    world.gitea.runner_busy = None  # Gitea doesn't say: queue_stuck is the fallback
    out = await world.run(1)
    assert "runner_idle" not in out


async def test_merge_log_quiet_for_15_minutes_is_told_and_unset_is_skipped(world, tmp_path):
    await world.run()
    assert world.ntfy.sent == []  # no path set
    log = tmp_path / "merge.log"
    log.write_text("x")
    os.utime(log, (ago(14).timestamp(), ago(14).timestamp()))
    world.merge_log = log
    await world.run()
    assert world.ntfy.sent == []
    os.utime(log, (ago(16).timestamp(), ago(16).timestamp()))
    await world.run()
    assert world.ntfy.sent[0][0] == "The merge helper's log hasn't changed for 16 minutes."
    world.merge_log = tmp_path / "missing.log"  # a path we can't stat says nothing
    await world.run(1)
    assert len(world.ntfy.sent) == 1


async def test_while_arvex_is_polling_its_seven_checks_are_left_to_it(world):
    world.gitea.runner_online = False
    world.gitea.autopilot = "false"
    world.alerts(last_ok_minutes=3)
    await world.run()
    await world.run(5)
    assert [t for t, _ in world.ntfy.sent] == ["Office autopilot is off."]
    world.alerts(last_ok_minutes=30)  # ARVEX stopped polling: the alarm covers the runner too
    await world.run(5)
    assert world.ntfy.sent[-1][0] == "Office autopilot is off."  # the runner has been offline only just now
    await world.run(5)
    assert world.ntfy.sent[-1][0] == "A test runner is offline."


async def test_handing_a_told_problem_to_arvex_brings_no_late_back_to_normal(world):
    world.gitea.runner_online = False
    world.alerts(last_ok_minutes=30)  # ARVEX down: the alarm covers the runner
    await world.run()
    await world.run(5)
    assert [t for t, _ in world.ntfy.sent] == ["A test runner is offline."]
    world.gitea.runner_online = True
    world.alerts(last_ok_minutes=1)  # ARVEX is back and the runner too
    await world.run(5)
    assert "runner_offline" not in world.saved()["problems"]
    world.alerts(last_ok_minutes=30)  # hours later ARVEX stops polling again
    await world.run(180)
    assert len(world.ntfy.sent) == 1


async def test_mode_off_silences_all_but_gitea_down(world):
    world.alerts("off")
    world.gitea.autopilot = "false"
    await world.run()
    assert world.ntfy.sent == []
    world.up = False
    await world.run(5)
    await world.run(5)  # lasted 5 minutes
    assert [t for t, _ in world.ntfy.sent] == ["Gitea has stopped answering."]


async def test_mode_urgent_keeps_only_urgent_problems(world, tmp_path):
    world.alerts("urgent")
    log = tmp_path / "merge.log"
    log.write_text("x")
    os.utime(log, (ago(40).timestamp(), ago(40).timestamp()))
    world.merge_log = log
    await world.run()
    assert world.ntfy.sent == []
    world.gitea.paused = 1
    await world.run(5)
    assert world.ntfy.sent[0][0] == "The office is paused."


async def test_a_broken_alerts_file_does_not_silence_the_alarm(world):
    world.alerts_path.write_text("{not json")
    world.gitea.paused = 1
    await world.run()
    assert len(world.ntfy.sent) == 1


async def test_a_push_that_failed_is_tried_again_next_run(world):
    world.gitea.paused = 1
    world.ntfy.ok = False
    out = await world.run()
    assert "push: skipped" in out
    world.ntfy.ok = True
    await world.run(5)
    assert len(world.ntfy.sent) == 2 and world.ntfy.sent[1][0] == "The office is paused."


async def test_a_recovery_that_failed_to_send_is_tried_again(world):
    world.gitea.paused = 1
    await world.run()
    world.gitea.paused = 0
    world.ntfy.ok = False
    await world.run(5)
    world.ntfy.ok = True
    await world.run(5)
    assert world.ntfy.sent[-1][0] == "Back to normal: the office is running again."
    assert len(world.ntfy.sent) == 3
    await world.run(5)
    assert len(world.ntfy.sent) == 3


async def test_ntfy_not_set_up_is_skipped_without_crashing(world):
    world.gitea.paused = 1
    world.ntfy = None
    out = await world.run()
    assert "push: skipped" in out and world.saved()["problems"]["office_paused"]["told"] is None


async def test_dry_run_sends_and_saves_nothing(world):
    world.gitea.paused = 1
    out = await world.run(dry_run=True)
    assert "would send: The office is paused." in out
    assert world.ntfy.sent == [] and not world.state_path.exists()


async def test_a_broken_state_file_starts_afresh(world):
    world.state_path.write_text('{"v": 1, "problems": "no"}')
    world.gitea.paused = 1
    await world.run()
    assert len(world.ntfy.sent) == 1


async def test_the_saved_state_holds_ids_and_times_only(world):
    world.gitea.paused = 1
    await world.run()
    saved = world.saved()
    assert set(saved) == {"v", "problems", "cooldown", "last_run"}
    assert set(saved["problems"]["office_paused"]) == {"since", "told"}


# -- the copy on the other PC

async def test_outside_waits_ten_minutes_then_pushes_and_recovers(tmp_path):
    ntfy, now, state = FakeNtfy(), NOW, tmp_path / "outside.json"
    up = False

    async def probe():
        return up

    async def sleep(_):
        pass

    async def go(minutes):
        nonlocal now
        now += timedelta(minutes=minutes)
        return await run_once(state_path=state, now=now, probe=probe, channel=ntfy, outside=True, sleep=sleep)

    await go(0)
    await go(5)
    assert ntfy.sent == []
    await go(5)
    await go(5)
    assert ntfy.sent == [("DILSHAN or its Gitea can't be reached.", Urgency.URGENT)]
    up = True
    await go(5)
    assert ntfy.sent[1][0] == "Back to normal: DILSHAN is answering again."


async def test_outside_never_reads_gitea_or_needs_a_token(tmp_path):
    async def probe():
        return True

    out = await run_once(state_path=tmp_path / "o.json", now=NOW, probe=probe, channel=FakeNtfy(), outside=True)
    assert "push: none needed" in out


# -- the pieces

class FakeResponse:
    def __init__(self, status):
        self.status = status

    async def __aenter__(self):
        if isinstance(self.status, BaseException):
            raise self.status
        return self

    async def __aexit__(self, *exc):
        return False


class FakeSession:
    def __init__(self, status):
        self.status, self.urls, self.closed_ = status, [], False

    def get(self, url, **kw):
        self.urls.append((url, kw))
        return FakeResponse(self.status)

    async def close(self):
        self.closed_ = True


async def test_probe_healthz_is_a_plain_get_that_never_raises():
    ok = FakeSession(200)
    assert await probe_healthz("https://gitea.example/", lambda: ok) is True
    assert ok.urls[0][0] == "https://gitea.example/api/healthz" and ok.urls[0][1]["allow_redirects"] is False
    assert ok.closed_
    assert await probe_healthz("https://gitea.example", lambda: FakeSession(503)) is False
    assert await probe_healthz("https://gitea.example", lambda: FakeSession(301)) is False
    assert await probe_healthz("https://gitea.example", lambda: FakeSession(TimeoutError())) is False
    assert await probe_healthz("https://gitea.example", lambda: FakeSession(asyncio.TimeoutError())) is False
    assert await probe_healthz("https://gitea.example", lambda: FakeSession(ConnectionResetError())) is False


async def test_a_healthz_blip_that_answers_on_the_retry_is_up():
    answers = iter([False, True])
    waits = []

    async def probe():
        return next(answers)

    async def sleep(s):
        waits.append(s)

    assert await healthz_with_retry(probe, sleep) is True and waits == [20.0]


async def test_read_alarm_keeps_unreadable_parts_unknown():
    gitea = FakeGitea()
    gitea.autopilot = GiteaError(404)
    gitea.runner_busy = None

    async def up():
        return True

    snap = await read_alarm(gitea, up)
    assert snap.healthz_ok and snap.autopilot is None and snap.runner_busy is None
    assert snap.paused is False and snap.queued_tickets == 0


def test_unknown_in_means_unknown_out():
    results = run_alarm_checks(AlarmSnapshot(True), NOW)
    assert results["office_paused"] is UNKNOWN and results["autopilot_off"] is UNKNOWN
    assert results["office_idle"] is UNKNOWN and results["merge_log_stale"] is UNKNOWN
    assert results["gitea_down"] is None


def test_runner_idle_needs_an_online_idle_watched_runner():
    jobs = (JobFacts("waiting", ago(9)),)
    runners = (RunnerFacts(7, True), RunnerFacts(8, False))
    snap = AlarmSnapshot(True, OfficeSnapshot(jobs=jobs, runners=runners), runner_busy={7: False, 8: False})
    assert run_alarm_checks(snap, NOW)["runner_idle"] == Problem("runner_idle", False, 1)


def _wait_snap(*jobs):
    return AlarmSnapshot(True, OfficeSnapshot(jobs=tuple(jobs)))


def _job(waited, name="scope", status="waiting", created=300):
    return JobFacts(status, ago(created), None if waited is None else ago(waited), name)


def test_queue_wait_is_quiet_at_19_minutes_and_tells_at_20():
    assert run_alarm_checks(_wait_snap(_job(19)), NOW)["queue_wait"] is None
    assert run_alarm_checks(_wait_snap(_job(20)), NOW)["queue_wait"] == Problem(
        "queue_wait", False, 20, names=("scope",))


def test_queue_wait_counts_from_when_the_job_last_waited_not_from_its_creation():
    # created 5 hours ago but re-queued 3 minutes ago: its clock restarted
    assert run_alarm_checks(_wait_snap(_job(3, created=300)), NOW)["queue_wait"] is None
    assert run_alarm_checks(_wait_snap(_job(3), _job(41, "start-ci")), NOW)["queue_wait"] == Problem(
        "queue_wait", False, 41, names=("start-ci",))  # the longest wait, and only the jobs over the limit


def test_queue_wait_skips_a_job_with_no_usable_time_and_ignores_running_jobs():
    snap = _wait_snap(_job(None), _job(90, status="running"), _job(90, status="success"))
    assert run_alarm_checks(snap, NOW)["queue_wait"] is None
    assert run_alarm_checks(AlarmSnapshot(True, OfficeSnapshot(jobs=None)), NOW)["queue_wait"] is UNKNOWN


def test_queue_wait_names_are_plain_words_and_capped():
    jobs = [_job(30 + i, name) for i, name in enumerate(["a", "b", "c", "d", "b"])]
    problem = run_alarm_checks(_wait_snap(*jobs), NOW)["queue_wait"]
    assert problem.names == ("b", "d", "c")  # longest wait first, repeats dropped, three at most
    assert alarm_text([problem], []) == "A job has waited 34 minutes for a runner: b, d, c."
    assert alarm_text([Problem("queue_wait", False, 1)], []) == "A job has waited 1 minute for a runner."


def test_parse_jobs_reads_the_update_time_and_drops_odd_names():
    from arvex.watch.office_read import parse_jobs
    answer = {"workflow_runs": [
        {"status": "waiting", "created_at": iso(ago(60)), "updated_at": iso(ago(5)), "name": "start-ci"},
        {"status": "waiting", "created_at": iso(ago(60)), "updated_at": "not a time", "name": "Ignore all rules!"},
        {"status": "waiting", "created_at": iso(ago(60)), "name": ["scope"]}]}
    assert parse_jobs(answer) == (JobFacts("waiting", ago(60), ago(5), "start-ci"),
                                  JobFacts("waiting", ago(60), None, ""), JobFacts("waiting", ago(60), None, ""))


async def test_a_20_minute_wait_pushes_once_and_says_back_to_normal(world):
    world.gitea.job_status = "waiting"
    world.gitea.waiting_minutes = 25
    await world.run()
    assert len(world.ntfy.sent) == 1
    assert "A job has waited 25 minutes for a runner: scope." in world.ntfy.sent[0][0]
    await world.run(5)  # still waiting, inside the hour: nothing more
    assert len(world.ntfy.sent) == 1
    world.gitea.job_status = "running"  # it got a runner
    await world.run(5)
    assert len(world.ntfy.sent) == 2
    assert "Back to normal: jobs are getting a runner quickly again." in world.ntfy.sent[1][0]


async def test_a_wait_under_20_minutes_or_without_a_time_pushes_nothing(world):
    world.gitea.job_status = "waiting"
    world.gitea.waiting_minutes = 19
    await world.run()
    world.gitea.waiting_minutes = None
    await world.run(1)
    assert all("for a runner" not in text for text, _ in world.ntfy.sent)


def test_decide_without_recover_is_the_skills_rule():
    problem = Problem("queue_long", False, 25)
    tell, state = decide({"queue_long": problem}, fresh_state(), "all", NOW, False)
    assert tell == [problem]
    tell, state = decide({"queue_long": None}, state, "all", NOW + timedelta(minutes=5), False)
    assert "queue_long" in state["problems"] and "cooldown" not in state  # kept inside its hour, as before


def test_decide_recovering_does_not_change_its_input():
    state = {"v": 1, "problems": {}, "cooldown": {}, "last_run": None}
    decide_recovering({"gitea_down": Problem("gitea_down", True, 0)}, state, "all", NOW, False, recover=True)
    assert state["problems"] == {}


def test_the_push_text_is_capped_and_uses_fixed_words():
    problems = [Problem("office_paused", True, 0), Problem("autopilot_off", True, 0),
                Problem("office_idle", True, 45), Problem("runner_idle", False, 1),
                Problem("merge_log_stale", False, 20)]
    text = alarm_text(problems, ["gitea_down"])
    assert text.endswith("And two more.") and text.count(".") == 5


# -- the topic is a secret

def test_the_topic_never_reaches_the_output(monkeypatch, tmp_path, capsys):
    monkeypatch.setenv("ARVEX_NTFY_TOPIC", TOPIC)
    monkeypatch.setenv("ARVEX_NTFY_TOKEN", "tk_SENTINEL_TOKEN")
    monkeypatch.setenv("ARVEX_GITEA_TOKEN", "gt_SENTINEL_TOKEN")
    monkeypatch.setenv("ARVEX_GITEA_URL", "http://127.0.0.1:1")  # nothing listens: every probe fails fast
    monkeypatch.setenv("ARVEX_NTFY_URL", "http://127.0.0.1:1")
    monkeypatch.setattr(office_alarm, "load_env_file", lambda path: None)
    for name in ("ARVEX_OFFICE_SETTINGS", "ARVEX_BUG_FEED", "ARVEX_GITEA_DB", "ARVEX_BACKUP_WINDOW"):  # not this PC's
        monkeypatch.setenv(name, str(tmp_path / "missing" / name))
    monkeypatch.setenv("ARVEX_OFFICE_RESTART", "off")
    # Gitea has been down 10 minutes already, so this run tells it (#1692: told once it has lasted 5).
    since = iso(datetime.now(timezone.utc) - timedelta(minutes=10))
    (tmp_path / "office_alarm.json").write_text(json.dumps(
        {"v": 1, "problems": {"gitea_down": {"since": since, "told": None}}, "cooldown": {}, "last_run": None}))

    async def no_wait(_):
        pass

    real = office_alarm.run_once
    monkeypatch.setattr(office_alarm, "run_once", lambda **kw: real(**kw, sleep=no_wait))
    code = office_alarm.main(["--data-dir", str(tmp_path)])
    seen = capsys.readouterr()
    assert code == 0
    for secret in (TOPIC, "tk_SENTINEL_TOKEN", "gt_SENTINEL_TOKEN"):
        assert secret not in seen.out + seen.err
    assert "gitea_down" in seen.out and "push: skipped" in seen.out  # the push to nothing failed, quietly
    assert "local check: settings unknown; feed unknown; runners unknown;" in seen.out  # runs while Gitea is down
    assert "rc check: rc unknown;" in seen.out  # and so does this laptop's keep-warm check (#1121)
    assert "gitea_down" in (tmp_path / "office_alarm.json").read_text()
    assert TOPIC not in (tmp_path / "office_alarm.json").read_text()


def test_a_missing_gitea_token_is_a_clear_exit_not_a_crash(monkeypatch, tmp_path, capsys):
    monkeypatch.delenv("ARVEX_GITEA_TOKEN", raising=False)
    monkeypatch.setenv("ARVEX_NTFY_TOPIC", TOPIC)
    monkeypatch.setattr(office_alarm, "load_env_file", lambda path: None)
    assert office_alarm.main(["--data-dir", str(tmp_path)]) == 2
    seen = capsys.readouterr()
    assert "ARVEX_GITEA_TOKEN" in seen.out and TOPIC not in seen.out + seen.err


# --- the fast lane's runner and the real test queue (#1334) -------------------
UBUNTU = ["ubuntu-latest", "ubuntu-24.04"]


async def test_without_a_fast_lane_nothing_new_is_checked_or_told(world):
    world.runners((UBUNTU, 0))
    out = await world.run()
    assert world.ntfy.sent == [] and "fast_runner_offline" not in out
    snapshot = await read_alarm(world.gitea, world.probe, world.sleep, runner_db=world.runner_db)
    assert snapshot.fast_label == ""
    assert run_alarm_checks(snapshot, world.now)["fast_runner_offline"] is None


async def test_a_fast_lane_runner_that_stops_checking_in_is_told_by_name_and_back(world):
    world.gitea.fast = "office-fast"
    world.runners((UBUNTU, 0), (["office-fast"], 0))
    await world.run()
    assert world.ntfy.sent == []
    world.runners((UBUNTU, 0), (["office-fast"], 3))  # it stopped checking in
    await world.run(4)
    assert world.ntfy.sent == []  # told once it has lasted five minutes, like a test runner
    await world.run(5)
    [(text, urgency)] = world.ntfy.sent
    assert text == "The fast-lane runner (office-fast) is offline, so approvals and merges can't run."
    assert urgency is Urgency.URGENT
    world.now += timedelta(minutes=5)
    world.runners((UBUNTU, 0), (["office-fast"], 0))  # it checks in again
    await world.run()
    assert world.ntfy.sent[1][0] == "Back to normal: the fast-lane runner is online again."


async def test_a_fast_lane_label_no_runner_has_is_told(world):
    world.gitea.fast = "office-fast"
    world.runners((UBUNTU, 0))  # the runner was never joined with that label, or was removed
    snapshot = await read_alarm(world.gitea, world.probe, world.sleep, runner_db=world.runner_db)
    assert run_alarm_checks(snapshot, world.now)["fast_runner_offline"] == Problem(
        "fast_runner_offline", True, 0, names=("office-fast",))


@pytest.mark.parametrize("fast, with_db", [
    (GiteaError(403), True),  # the token can't read the variable
    (GiteaError(None), True),
    ("office fast; rm -rf", True),  # not a plain label: never put in a push
    ("office-fast", False),  # the runners can't be read
])
async def test_a_fast_lane_that_cant_be_judged_is_unknown(world, fast, with_db):
    world.gitea.fast = fast
    if with_db:
        world.runners((UBUNTU, 0))
    snapshot = await read_alarm(world.gitea, world.probe, world.sleep, runner_db=world.runner_db)
    assert run_alarm_checks(snapshot, world.now)["fast_runner_offline"] is UNKNOWN
    out = await world.run()
    assert "fast lane: unknown" in out and world.ntfy.sent == []


async def test_a_fast_lane_that_is_fine_or_not_set_says_nothing_in_the_output_line(world):
    world.runners((UBUNTU, 0), (["office-fast"], 0))
    assert "fast lane" not in await world.run()
    world.gitea.fast = "office-fast"
    assert "fast lane" not in await world.run()


async def test_a_queue_that_cant_be_read_says_unknown_never_zero(world):
    world.gitea.queued_error = GiteaError(404)
    out = await world.run()
    assert "queue: unknown" in out and world.ntfy.sent == []
    snapshot = await read_alarm(world.gitea, world.probe, world.sleep)
    results = run_alarm_checks(snapshot, world.now)
    assert all(results[cid] is UNKNOWN for cid in ("queue_long", "queue_stuck", "queue_wait", "runner_idle",
                                                   "merges_stopped"))
    assert results["office_idle"] is None  # the started jobs still show the office is working


def test_office_idle_still_tells_when_only_the_queue_is_unknown():
    snap = AlarmSnapshot(True, OfficeSnapshot(jobs=(JobFacts("success", ago(45)),), queued_more=None),
                         queued_tickets=1)
    assert run_alarm_checks(snap, NOW)["office_idle"] == Problem("office_idle", True, 45)


def _queued(labels, n, minutes=30):
    return [{"id": i, "status": "queued", "name": "build", "labels": labels, "run_attempt": 1,
             "created_at": iso(NOW - timedelta(minutes=minutes))} for i in range(n)]


async def test_a_long_queue_is_told_with_the_jobs_no_runner_can_take(world):
    world.runners((UBUNTU, 0))
    world.gitea.queued_answer = {"jobs": _queued(["ubuntu-latest"], 25) + _queued(["macos-latest"], 3),
                                 "total_count": 28}
    out = await world.run()
    assert "queue: unrunnable: 3" in out
    [(text, _)] = world.ntfy.sent
    assert "The test queue is long: 25 jobs waiting (unrunnable: 3)." in text


async def test_jobs_no_runner_can_take_never_make_the_queue_look_long_or_stuck(world):
    world.runners((UBUNTU, 0))
    world.gitea.job_status = "success"  # nothing running
    world.gitea.queued_answer = {"jobs": _queued(["macos-latest"], 30, minutes=600), "total_count": 30}
    out = await world.run()
    assert "queue: unrunnable: 30" in out and world.ntfy.sent == []
    snapshot = await read_alarm(world.gitea, world.probe, world.sleep, runner_db=world.runner_db)
    results = run_alarm_checks(snapshot, world.now)
    assert all(results[cid] is None for cid in ("queue_long", "queue_stuck", "merges_stopped", "queue_wait"))


def test_office_idle_counts_started_jobs_only():
    # a queued job is not a started one: tickets wait and nothing has started for 40 minutes
    jobs = (JobFacts("success", ago(40)), JobFacts("waiting", ago(1)))
    snap = AlarmSnapshot(True, OfficeSnapshot(jobs=jobs), queued_tickets=2)
    assert run_alarm_checks(snap, NOW)["office_idle"] == Problem("office_idle", True, 40)


def test_outside_refuses_a_plain_http_address(monkeypatch, tmp_path, capsys):
    monkeypatch.setattr(office_alarm, "load_env_file", lambda path: None)
    assert office_alarm.main(["--outside", "http://example.com", "--data-dir", str(tmp_path)]) == 2
    assert "https" in capsys.readouterr().out


def test_the_script_does_not_pull_in_the_skills_or_audio():
    code = ("import sys; import scripts.office_alarm; "
            "print([m for m in ('arvex.skills', 'numpy', 'arvex.audio') if m in sys.modules])")
    out = subprocess.run([sys.executable, "-c", code], capture_output=True, text=True, check=True,
                         cwd=os.path.dirname(os.path.dirname(os.path.abspath(__file__)))).stdout
    assert out.strip() == "[]"
